import yfinance as yf
import pandas as pd
import os
from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
import logging

# Configure logging
logging.basicConfig(level=logging.INFO)
logger = logging.getLogger(__name__)

def download_chilean_data(tickers, start_date="2021-01-01", end_date="2024-01-01"):
    data_frames = []
    logger.info(f"Downloading data for tickers: {tickers}")
    
    for t in tickers:
        try:
            df = yf.download(t, start=start_date, end=end_date, progress=False)
            if df.empty: continue
            if isinstance(df.columns, pd.MultiIndex):
                df.columns = df.columns.get_level_values(0)
            
            df = df.reset_index()[['Date', 'Close']]
            df.columns = ['timestamp', 'target']
            df['item_id'] = t
            data_frames.append(df)
        except Exception as e:
            logger.error(f"Error downloading {t}: {e}")

    full_df = pd.concat(data_frames)
    return TimeSeriesDataFrame.from_data_frame(full_df, id_column="item_id", timestamp_column="timestamp")

def train_foundation_model(train_data, model_path="../models/foundation_chronos", prediction_length=10):
    logger.info("Starting Foundation Model Fine-Tuning...")
    predictor = TimeSeriesPredictor(
        prediction_length=prediction_length,
        target="target",
        eval_metric="MASE",
        path=model_path
    )
    predictor.fit(
        train_data,
        presets="chronos_small",
        hyperparameters={"Chronos": {"fine_tune": True, "epochs": 15, "learning_rate": 1e-4}}
    )
    logger.info(f"Foundation Model saved to {model_path}")

if __name__ == "__main__":
    CHILEAN_TICKERS = ["SQM-B.SN", "CHILE.SN", "COPEC.SN", "CMPC.SN", "ENELAM.SN"]
    data = download_chilean_data(CHILEAN_TICKERS)
    data = data.fill_missing_values()
    train_foundation_model(data)
