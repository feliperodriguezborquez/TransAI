#!/usr/bin/env python3
"""
TransAI Demo: GRPO-Based Portfolio Optimization

This script demonstrates the full TransAI pipeline:
1. Download sample data from Yahoo Finance
2. Build the World Model and GRPO Agent
3. Train the system (abbreviated for demo)
4. Evaluate on held-out data

Usage:
    python -m transai.demo --quick    # Quick demo with minimal training
    python -m transai.demo --full     # Full training (takes hours)
"""

import argparse
import logging
import numpy as np
import torch
from pathlib import Path
from torch.utils.data import DataLoader
import warnings

warnings.filterwarnings('ignore')
logging.basicConfig(
    level=logging.INFO,
    format='%(asctime)s - %(name)s - %(levelname)s - %(message)s'
)
logger = logging.getLogger(__name__)

from transai.config import (
    WorldModelConfig, AgentConfig, EnvConfig,
    TrainingConfig, DataConfig
)
from transai.data.loader import download_sp500_data, download_chile_data, download_macro_data
from transai.data.preprocessor import preprocess_ohlcv, create_point_in_time_universe, create_stock_mask
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.agent import PortfolioPolicy, GRPOAgent
from transai.training import WorldModelTrainer
from transai.training.world_model_trainer import TimeSeriesDataset
from transai.utils.metrics import compute_all_metrics


def prepare_demo_data(n_stocks: int = 20, n_days: int = 500) -> dict:
    """
    Prepare synthetic demo data for quick testing.
    
    For real usage, replace with actual Yahoo Finance data.
    """
    logger.info("Generating synthetic demo data...")
    
    # Synthetic OHLCV
    np.random.seed(42)
    
    # Generate correlated returns
    base_returns = np.random.randn(n_days) * 0.01
    
    ohlcv = np.zeros((n_days, n_stocks, 5))
    for i in range(n_stocks):
        # Each stock has some correlation with market + idiosyncratic risk
        stock_returns = 0.5 * base_returns + 0.5 * np.random.randn(n_days) * 0.02
        
        # Build price series
        close = 100 * np.exp(np.cumsum(stock_returns))
        
        # Add noise for O/H/L
        ohlcv[:, i, 0] = close * (1 + np.random.randn(n_days) * 0.005)  # Open
        ohlcv[:, i, 1] = close * (1 + np.abs(np.random.randn(n_days) * 0.01))  # High
        ohlcv[:, i, 2] = close * (1 - np.abs(np.random.randn(n_days) * 0.01))  # Low
        ohlcv[:, i, 3] = close  # Close
        ohlcv[:, i, 4] = np.random.randint(1e6, 1e7, n_days)  # Volume
    
    # Compute returns
    returns = np.zeros((n_days, n_stocks))
    returns[1:] = (ohlcv[1:, :, 3] - ohlcv[:-1, :, 3]) / (ohlcv[:-1, :, 3] + 1e-8)
    
    # No masks (all stocks available)
    masks = np.zeros((n_days, n_stocks), dtype=bool)
    
    # Synthetic macro (VIX-like)
    macro = np.zeros((n_days, 3))
    macro[:, 0] = 4.5 + np.cumsum(np.random.randn(n_days) * 0.05)  # Copper
    macro[:, 1] = 900 + np.cumsum(np.random.randn(n_days) * 10)  # USD/CLP
    macro[:, 2] = 20 + np.abs(20 * np.sin(np.arange(n_days) / 100))  # VIX
    
    return {
        'ohlcv': ohlcv,
        'returns': returns,
        'masks': masks,
        'macro': macro,
        'tickers': [f'STOCK_{i}' for i in range(n_stocks)],
    }


def run_demo(quick: bool = True):
    """Run the TransAI demonstration."""
    
    # Device
    device = 'cuda' if torch.cuda.is_available() else 'cpu'
    logger.info(f"Using device: {device}")
    
    # Configuration
    wm_config = WorldModelConfig(
        d_model=64 if quick else 128,
        n_heads=4 if quick else 8,
        n_layers=2 if quick else 3,
        seq_len=60,
        horizon=14,
        n_features=5,
        patch_len=12,
        stride=6,
    )
    
    agent_config = AgentConfig(
        n_scenarios=16 if quick else 64,
        cash_bias_k=2.0,
        fear_factor=1.5,
    )
    
    train_config = TrainingConfig(
        learning_rate=1e-3,
        batch_size=8 if quick else 32,
        pretrain_epochs=5 if quick else 50,
    )
    
    # Prepare data
    data = prepare_demo_data(
        n_stocks=10 if quick else 50,
        n_days=250 if quick else 1000,
    )
    
    n_days = len(data['ohlcv'])
    n_stocks = data['ohlcv'].shape[1]
    
    # Normalize OHLCV (simple z-score for demo)
    ohlcv_normalized = np.zeros_like(data['ohlcv'])
    for i in range(n_stocks):
        for j in range(5):
            series = data['ohlcv'][:, i, j]
            ohlcv_normalized[:, i, j] = (series - series.mean()) / (series.std() + 1e-8)
    
    # Create dataset
    seq_len = wm_config.seq_len
    horizon = wm_config.horizon
    
    dataset = TimeSeriesDataset(
        ohlcv_data=ohlcv_normalized,
        returns_data=data['returns'],
        masks=data['masks'],
        seq_len=seq_len,
        horizon=horizon,
    )
    
    # Split train/val
    train_size = int(0.8 * len(dataset))
    val_size = len(dataset) - train_size
    train_dataset, val_dataset = torch.utils.data.random_split(
        dataset, [train_size, val_size]
    )
    
    train_loader = DataLoader(train_dataset, batch_size=train_config.batch_size, shuffle=True)
    val_loader = DataLoader(val_dataset, batch_size=train_config.batch_size, shuffle=False)
    
    logger.info(f"Dataset size: {len(dataset)} samples")
    logger.info(f"Train: {train_size}, Val: {val_size}")
    
    # Build World Model
    logger.info("Building World Model...")
    world_model = ProbabilisticWorldModel(wm_config)
    logger.info(f"World Model parameters: {sum(p.numel() for p in world_model.parameters()):,}")
    
    # Train World Model
    logger.info("Training World Model...")
    wm_trainer = WorldModelTrainer(world_model, train_config, device=device)
    
    history = wm_trainer.train(
        train_loader=train_loader,
        val_loader=val_loader,
        n_epochs=train_config.pretrain_epochs,
    )
    
    logger.info(f"Final train loss: {history['train_losses'][-1]:.4f}")
    logger.info(f"Final val loss: {history['val_losses'][-1]:.4f}")
    
    # Build Policy and Agent
    logger.info("Building GRPO Agent...")
    policy = PortfolioPolicy(
        d_model=wm_config.d_model,
        config=agent_config,
    )
    
    agent = GRPOAgent(
        world_model=world_model,
        policy=policy,
        config=agent_config,
    )
    agent = agent.to(device)
    
    logger.info(f"Policy parameters: {sum(p.numel() for p in policy.parameters()):,}")
    
    # Quick evaluation
    logger.info("Evaluating agent...")
    agent.eval()
    
    with torch.no_grad():
        # Get a sample batch
        sample = next(iter(val_loader))
        x = sample['x'].to(device)
        mask = sample['mask'].to(device)
        
        # Get agent's decision
        grpo_output = agent.evaluate_scenarios(x, mask)
        
        weights = grpo_output.action
        
        # Log results
        avg_cash_weight = weights[:, -1].mean().item()
        max_stock_weight = weights[:, :-1].max().item()
        
        logger.info(f"Sample allocation:")
        logger.info(f"  Average cash weight: {avg_cash_weight:.1%}")
        logger.info(f"  Max single stock weight: {max_stock_weight:.1%}")
        logger.info(f"  Expected return: {grpo_output.expected_return.mean().item():.4f}")
        logger.info(f"  Risk (variance): {grpo_output.risk.mean().item():.4f}")
        logger.info(f"  Utility: {grpo_output.utility.mean().item():.4f}")
    
    # Test Cash Bias effect
    logger.info("\nTesting Cash Bias effect...")
    
    cash_biases = [0.0, 2.0, 5.0]
    for k in cash_biases:
        agent.policy.set_cash_bias(k)
        
        with torch.no_grad():
            grpo_output = agent.evaluate_scenarios(x, mask)
            avg_cash = grpo_output.action[:, -1].mean().item()
            
        logger.info(f"  K={k:.1f}: Cash weight = {avg_cash:.1%}")
    
    logger.info("\n" + "="*50)
    logger.info("Demo complete!")
    logger.info("="*50)
    
    if quick:
        logger.info("\nThis was a quick demo with synthetic data and minimal training.")
        logger.info("For production use:")
        logger.info("  1. Run with --full flag for full training")
        logger.info("  2. Use real market data from Yahoo Finance")
        logger.info("  3. Pre-train on S&P 500, fine-tune on Chilean stocks")


def main():
    parser = argparse.ArgumentParser(description="TransAI Demo")
    parser.add_argument('--quick', action='store_true', help='Quick demo with minimal training')
    parser.add_argument('--full', action='store_true', help='Full training (takes hours)')
    
    args = parser.parse_args()
    
    quick = not args.full
    run_demo(quick=quick)


if __name__ == '__main__':
    main()
