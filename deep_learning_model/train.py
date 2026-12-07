import yfinance as yf
import pandas as pd
from neuralforecast import NeuralForecast
from neuralforecast.models import NHITS, TSMixer
import logging

logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def prepare_dl_data(tickers, start="2021-01-01", end="2024-01-01"):
    data_frames = []
    for t in tickers:
        df = yf.download(t, start=start, end=end, progress=False)
        if isinstance(df.columns, pd.MultiIndex):
            df.columns = df.columns.get_level_values(0)
        df = df.reset_index()[['Date', 'Close']]
        df.columns = ['ds', 'y'] # NeuralForecast expects ds and y
        df['unique_id'] = t
        data_frames.append(df)
    
    return pd.concat(data_frames).reset_index(drop=True)

def train_dl_model(df):
    logger.info("Training Deep Learning Models (NHITS & TSMixer)...")
    
    # NHITS is excellent for long-term and complex patterns with low hardware cost
    # TSMixer is a lightweight MLP-based mixer from Google
    models = [
        NHITS(h=10, input_size=30, max_steps=100, scaler_type='robust'),
        TSMixer(h=10, input_size=30, n_series=len(df['unique_id'].unique()), max_steps=100)
    ]
    
    nf = NeuralForecast(models=models, freq='B')
    nf.fit(df=df)
    
    # Save model
    os.makedirs("../models/dl_models", exist_ok=True)
    nf.save(path="../models/dl_models", overwrite=True)
    logger.info("Deep Learning models saved to ../models/dl_models")

if __name__ == "__main__":
    import os
    CHILEAN_TICKERS = ["SQM-B.SN", "CHILE.SN", "COPEC.SN", "CMPC.SN", "ENELAM.SN"]
    data = prepare_dl_data(CHILEAN_TICKERS)
    train_dl_model(data)
