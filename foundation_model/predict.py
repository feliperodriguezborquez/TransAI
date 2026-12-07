import yfinance as yf
import pandas as pd
import torch
import matplotlib.pyplot as plt
from autogluon.timeseries import TimeSeriesDataFrame, TimeSeriesPredictor
import os

def run_foundation_inference(ticker="SQM-B.SN", model_path="../models/foundation_chronos"):
    if not os.path.exists(model_path):
        print("Error: Model not found.")
        return

    predictor = TimeSeriesPredictor.load(model_path)
    df = yf.download(ticker, period="6mo", progress=False)
    if isinstance(df.columns, pd.MultiIndex):
        df.columns = df.columns.get_level_values(0)
    
    df = df.reset_index()[['Date', 'Close']]
    df.columns = ['timestamp', 'target']
    df['item_id'] = ticker
    
    ts_data = TimeSeriesDataFrame.from_data_frame(df).fill_missing_values()
    predictions = predictor.predict(ts_data)
    
    plt.figure(figsize=(12, 6))
    history = df.tail(30)
    plt.plot(pd.to_datetime(history['timestamp']), history['target'], color='black', label='History')
    pred_entry = predictions.loc[ticker]
    plt.plot(pred_entry.index, pred_entry['mean'], color='blue', label='Chronos Prediction')
    plt.fill_between(pred_entry.index, pred_entry['0.1'], pred_entry['0.9'], color='blue', alpha=0.2)
    plt.title(f"Foundation Model (Chronos) - {ticker}")
    plt.legend()
    plt.show()

if __name__ == "__main__":
    run_foundation_inference("SQM-B.SN")
