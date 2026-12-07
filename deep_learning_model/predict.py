import yfinance as yf
import pandas as pd
import matplotlib.pyplot as plt
from neuralforecast import NeuralForecast
import os

def run_dl_inference(ticker="SQM-B.SN", model_path="../models/dl_models"):
    if not os.path.exists(model_path):
        print("Error: DL Models not found.")
        return

    print(f"--- DL Inference for {ticker} ---")
    nf = NeuralForecast.load(path=model_path)
    
    # Get recent data
    df = yf.download(ticker, period="6mo", progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    df = df.reset_index()[['Date', 'Close']]
    df.columns = ['ds', 'y']
    df['unique_id'] = ticker
    
    # Predict
    forecasts = nf.predict(df=df)
    
    # Plot
    plt.figure(figsize=(12, 6))
    history = df.tail(30)
    plt.plot(pd.to_datetime(history['ds']), history['y'], color='black', label='History')
    
    if 'NHITS' in forecasts.columns:
        plt.plot(forecasts.index, forecasts['NHITS'], label='NHITS Prediction', linestyle='--')
    if 'TSMixer' in forecasts.columns:
        plt.plot(forecasts.index, forecasts['TSMixer'], label='TSMixer Prediction', linestyle=':')
        
    plt.title(f"Deep Learning Models - {ticker}")
    plt.legend()
    plt.grid(True, alpha=0.3)
    plt.show()

if __name__ == "__main__":
    run_dl_inference("SQM-B.SN")
