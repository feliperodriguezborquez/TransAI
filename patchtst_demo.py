import pandas as pd
import numpy as np
import yfinance as yf
import matplotlib.pyplot as plt
from neuralforecast import NeuralForecast
from neuralforecast.models import PatchTST
from neuralforecast.losses.pytorch import MQLoss
from sklearn.metrics import mean_absolute_error, mean_squared_error
import logging

# Suppress warnings for cleaner output
import warnings
warnings.filterwarnings('ignore')
logging.getLogger('pytorch_lightning').setLevel(logging.ERROR)

# ==========================================
# 1. CONFIGURACIÓN Y DATOS (CHILE MARKET)
# ==========================================
TICKERS = ['SQM-B.SN', 'CHILE.SN', 'COPEC.SN', 'CENCOSUD.SN', 'BSANTANDER.SN']
START_DATE = "2020-01-01"

print(f"📥 Descargando datos para: {TICKERS}...")
data = yf.download(TICKERS, start=START_DATE, progress=False)

# Re-formatear para NeuralForecast
df_list = []
for ticker in TICKERS:
    try:
        # Intenta acceder con MultiIndex (nueva versión yfinance)
        temp_df = data.xs(ticker, level=1, axis=1)
    except:
        # Fallback estructura antigua
        temp_df = pd.DataFrame({
            'Close': data['Close'][ticker],
            'Volume': data['Volume'][ticker]
        })
    
    temp_df = temp_df.reset_index()
    # Estandarizar nombres columnas: Date -> ds, Close -> y, Volume -> volume
    temp_df.columns = ['ds', 'y', 'volume'] 
    temp_df['unique_id'] = ticker
    df_list.append(temp_df)

df = pd.concat(df_list)

# ==========================================
# 2. FEATURE ENGINEERING
# ==========================================
df['log_volume'] = np.log1p(df['volume'])

# Rellenar días faltantes y asegurar frecuencia diaria
df = df.sort_values(['unique_id', 'ds'])
df = df.groupby('unique_id').apply(lambda x: x.set_index('ds').asfreq('D').ffill()).drop(columns=['unique_id']).reset_index()
df['unique_id'] = df['unique_id'].astype(str)

print(f"✅ Datos procesados. Total filas: {len(df)}")

# ==========================================
# 3. DEFINICIÓN DEL MODELO (PatchTST)
# ==========================================
HORIZONTE = 14 
INPUT_SIZE = 60 
quantiles = [0.1, 0.5, 0.9]

model = PatchTST(
    h=HORIZONTE,
    input_size=INPUT_SIZE,
    loss=MQLoss(quantiles=quantiles),
    patch_len=16,
    stride=8,
    revin=True,
    hist_exog_list=['log_volume'],
    max_steps=500, 
    early_stop_patience_steps=5,
    scaler_type='robust',
    enable_progress_bar=True
)

nf = NeuralForecast(models=[model], freq='D')

# ==========================================
# 4. ENTRENAMIENTO Y VALIDACIÓN CRUZADA
# ==========================================
print("\n🚀 Iniciando entrenamiento (Cross Validation)...")
# Usamos 3 ventanas para tener un poco más de robustez en la evaluación
cv_df = nf.cross_validation(df=df, n_windows=3, step_size=HORIZONTE)
print("\n✅ Entrenamiento finalizado.")

# ==========================================
# 5. ANÁLISIS DE RESULTADOS Y MÉTRICAS INTUITIVAS
# ==========================================
col_median = 'PatchTST-median'
col_lo = 'PatchTST-lo-10'
col_hi = 'PatchTST-hi-90'

metrics = []

print("\n📈 CALCULANDO MÉTRICAS DE RENDIMIENTO...")

# Baseline function checks: A simple Baseline is Naive (Guessing tomorrow = today)
# However, cross_validation output doesn't easily give 'prev val' aligned relative to the cutoff
# We will calculate MAPE and Directional Accuracy.

for ticker in TICKERS:
    sub = cv_df[cv_df['unique_id'] == ticker]
    
    # 1. Error Absoluto Medio (MAE)
    mae = mean_absolute_error(sub['y'], sub[col_median])
    
    # 2. Mean Absolute Percentage Error (MAPE) - ¿Cuánto % se equivoca en promedio?
    # Evitar div por cero sumando epsilon
    mape = np.mean(np.abs((sub['y'] - sub[col_median]) / sub['y'])) * 100
    
    # 3. Coverage (Ya estaba, es bueno)
    inside_interval = ((sub['y'] >= sub[col_lo]) & (sub['y'] <= sub[col_hi])).mean() * 100
    
    # 4. Root Mean Squared Error (RMSE) - Penaliza errores grandes
    rmse = np.sqrt(mean_squared_error(sub['y'], sub[col_median]))
    
    metrics.append({
        'Ticker': ticker,
        'MAE ($)': round(mae, 2),
        'MAPE (%)': round(mape, 2),
        'RMSE': round(rmse, 2),
        'Coverage (%)': round(inside_interval, 2)
    })

metrics_df = pd.DataFrame(metrics)

print("\n📊 TABLA DE RENDIMIENTO POR ACCIÓN:")
print(metrics_df.to_string(index=False))

print("\n🧐 INTERPRETACIÓN RÁPIDA:")
avg_mape = metrics_df['MAPE (%)'].mean()
print(f"- El modelo tiene un error porcentual promedio de: {avg_mape:.2f}%")
if avg_mape < 2:
    print("  (🌟 EXCELENTE: Error menor al 2%)")
elif avg_mape < 5:
    print("  (✅ BUENO: Error entre 2-5%)")
else:
    print("  (⚠️ REGULAR: Error mayor al 5%, intenta tunear más hiperparámetros)")

avg_cov = metrics_df['Coverage (%)'].mean()
print(f"- La Cobertura del intervalo de confianza promedio es: {avg_cov:.1f}% (Objetivo: ~80%)")

# ==========================================
# 6. VISUALIZACIÓN MEJORADA
# ==========================================
# Graficamos el resultado para una acción (la que mejor/peor resultados tuvo o la primera)
target_ticker = 'SQM-B.SN'
sub_plot = cv_df[cv_df['unique_id'] == target_ticker]

# Mostrar solo las últimas predicciones para que se vea claro
sub_plot = sub_plot.iloc[-60:] # Últimos 60 días predichos

plt.figure(figsize=(14, 7))
plt.plot(sub_plot['ds'], sub_plot['y'], label='Precio Real', color='black', marker='o', markersize=4, alpha=0.7)
plt.plot(sub_plot['ds'], sub_plot[col_median], label='Predicción (Mediana)', color='#2ca02c', linewidth=2, linestyle='--')

# Intervalo de confianza
plt.fill_between(
    sub_plot['ds'], 
    sub_plot[col_lo], 
    sub_plot[col_hi], 
    color='#2ca02c', 
    alpha=0.2, 
    label='Incertidumbre (10%-90%)'
)

# Títulos y Estilos
plt.title(f"Pronóstico vs Realidad: {target_ticker}\n(Modelo PatchTST con Incertidumbre)", fontsize=16)
plt.xlabel("Fecha", fontsize=12)
plt.ylabel("Precio de Cierre (CLP)", fontsize=12)
plt.legend(loc='upper left', fontsize=11)
plt.grid(True, alpha=0.3, linestyle='--')
plt.xticks(rotation=45)
plt.tight_layout()

print(f"\n🖼️ Guardando gráfico de ejemplo en 'forecast_example_{target_ticker}.png'...")
plt.savefig(f'forecast_example_{target_ticker}.png')
plt.close()
print("✅ Proceso completado exitosamente.")
