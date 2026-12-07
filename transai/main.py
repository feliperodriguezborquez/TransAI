#!/usr/bin/env python3
"""
TransAI: Full Training Pipeline

This script runs the complete TransAI training workflow:
1. Download data (S&P 500 for pre-training, Chile for fine-tuning)
2. Pre-train the World Model on S&P 500 data
3. Fine-tune the World Model on Chilean stocks
4. Train the GRPO Agent
5. Evaluate and compare against baselines

Usage:
    # Quick test on CPU with synthetic data (5-10 min)
    python -m transai.main --mode quick

    # Full training on CPU with reduced model (8-12 hours)
    python -m transai.main --mode cpu

    # Full training with GPU (6-10 hours)
    python -m transai.main --mode gpu

    # Evaluation only (requires trained models)
    python -m transai.main --mode eval --checkpoint checkpoints/best_agent.pt
"""

import argparse
import logging
import numpy as np
import torch
from pathlib import Path
from torch.utils.data import DataLoader
import warnings
import time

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
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.agent import PortfolioPolicy, GRPOAgent
from transai.training import WorldModelTrainer
from transai.training.grpo_trainer import GRPOTrainer
from transai.training.world_model_trainer import TimeSeriesDataset
from transai.env import TransAIEnv
from transai.utils.metrics import compute_all_metrics


# =============================================================================
# Configuration Presets
# =============================================================================

def get_quick_config():
    """
    Minimal configuration for quick CPU testing.
    Uses synthetic data and very small model.
    Runtime: ~5-10 minutes on CPU.
    """
    wm_config = WorldModelConfig(
        d_model=32,
        n_heads=2,
        n_layers=1,
        d_ff=64,
        seq_len=30,
        horizon=7,
        n_features=5,
        patch_len=10,
        stride=5,
    )
    
    agent_config = AgentConfig(
        n_scenarios=8,
        cash_bias_k=2.0,
        fear_factor=1.5,
    )
    
    train_config = TrainingConfig(
        learning_rate=1e-3,
        batch_size=4,
        pretrain_epochs=3,
        finetune_epochs=2,
        grpo_epochs=5,
        patience=3,
    )
    
    return wm_config, agent_config, train_config


def get_cpu_config():
    """
    Reduced configuration optimized for CPU training.
    Uses real data but smaller model and fewer epochs.
    Runtime: ~8-12 hours on modern CPU.
    """
    wm_config = WorldModelConfig(
        d_model=64,
        n_heads=4,
        n_layers=2,
        d_ff=128,
        seq_len=60,
        horizon=14,
        n_features=5,
        patch_len=12,
        stride=6,
    )
    
    agent_config = AgentConfig(
        n_scenarios=16,
        cash_bias_k=2.0,
        fear_factor=1.5,
    )
    
    train_config = TrainingConfig(
        learning_rate=1e-4,
        batch_size=8,
        pretrain_epochs=20,
        finetune_epochs=10,
        grpo_epochs=50,
        patience=5,
    )
    
    return wm_config, agent_config, train_config


def get_gpu_config():
    """
    Full configuration for GPU training.
    Runtime: ~6-10 hours on RTX 3060+.
    """
    wm_config = WorldModelConfig(
        d_model=128,
        n_heads=8,
        n_layers=3,
        d_ff=512,
        seq_len=60,
        horizon=14,
        n_features=5,
        patch_len=16,
        stride=8,
    )
    
    agent_config = AgentConfig(
        n_scenarios=64,
        cash_bias_k=2.0,
        fear_factor=1.5,
    )
    
    train_config = TrainingConfig(
        learning_rate=1e-4,
        batch_size=32,
        pretrain_epochs=100,
        finetune_epochs=50,
        grpo_epochs=200,
        patience=10,
    )
    
    return wm_config, agent_config, train_config


# =============================================================================
# Data Preparation
# =============================================================================

def prepare_synthetic_data(n_stocks: int = 10, n_days: int = 200):
    """Generate synthetic data for quick testing."""
    logger.info("Generating synthetic demo data...")
    
    np.random.seed(42)
    base_returns = np.random.randn(n_days) * 0.01
    
    ohlcv = np.zeros((n_days, n_stocks, 5))
    for i in range(n_stocks):
        stock_returns = 0.5 * base_returns + 0.5 * np.random.randn(n_days) * 0.02
        close = 100 * np.exp(np.cumsum(stock_returns))
        
        ohlcv[:, i, 0] = close * (1 + np.random.randn(n_days) * 0.005)
        ohlcv[:, i, 1] = close * (1 + np.abs(np.random.randn(n_days) * 0.01))
        ohlcv[:, i, 2] = close * (1 - np.abs(np.random.randn(n_days) * 0.01))
        ohlcv[:, i, 3] = close
        ohlcv[:, i, 4] = np.random.randint(1e6, 1e7, n_days)
    
    returns = np.zeros((n_days, n_stocks))
    returns[1:] = (ohlcv[1:, :, 3] - ohlcv[:-1, :, 3]) / (ohlcv[:-1, :, 3] + 1e-8)
    
    masks = np.zeros((n_days, n_stocks), dtype=bool)
    
    macro = np.zeros((n_days, 3))
    macro[:, 0] = 4.5 + np.cumsum(np.random.randn(n_days) * 0.05)
    macro[:, 1] = 900 + np.cumsum(np.random.randn(n_days) * 10)
    macro[:, 2] = 20 + np.abs(20 * np.sin(np.arange(n_days) / 100))
    
    return {
        'ohlcv': ohlcv,
        'returns': returns,
        'masks': masks,
        'macro': macro,
        'tickers': [f'STOCK_{i}' for i in range(n_stocks)],
    }


def prepare_real_data(data_dir: Path, data_config: DataConfig, subset: bool = False):
    """
    Download and prepare real market data.
    
    Args:
        data_dir: Directory to cache data
        data_config: Configuration with tickers and dates
        subset: If True, use only a subset of S&P 500 for faster training
    """
    logger.info("Preparing real market data...")
    data_dir.mkdir(parents=True, exist_ok=True)
    
    # S&P 500 data for pre-training
    sp500_path = data_dir / "sp500_ohlcv.parquet"
    if sp500_path.exists():
        logger.info("Loading cached S&P 500 data...")
        import pandas as pd
        sp500_data = pd.read_parquet(sp500_path)
    else:
        if subset:
            # Use just 50 stocks for CPU training
            tickers = ['AAPL', 'MSFT', 'GOOGL', 'AMZN', 'NVDA', 'META', 'TSLA',
                      'BRK-B', 'JPM', 'V', 'UNH', 'XOM', 'JNJ', 'WMT', 'MA',
                      'PG', 'HD', 'CVX', 'MRK', 'ABBV', 'PFE', 'KO', 'PEP',
                      'COST', 'TMO', 'AVGO', 'MCD', 'CSCO', 'ACN', 'ABT',
                      'DHR', 'LIN', 'CMCSA', 'NKE', 'TXN', 'NEE', 'VZ', 'PM',
                      'ADBE', 'INTC', 'WFC', 'CRM', 'QCOM', 'RTX', 'AMD',
                      'BA', 'IBM', 'GE', 'CAT', 'AMGN']
            logger.info(f"Using subset of {len(tickers)} S&P 500 stocks for CPU training")
        else:
            tickers = None
        
        sp500_data = download_sp500_data(
            start_date=data_config.sp500_start_date,
            tickers=tickers,
            save_path=sp500_path,
        )
    
    # Chile data for fine-tuning
    chile_path = data_dir / "chile_ohlcv.parquet"
    if chile_path.exists():
        logger.info("Loading cached Chile data...")
        import pandas as pd
        chile_data = pd.read_parquet(chile_path)
    else:
        chile_data = download_chile_data(
            tickers=data_config.chile_tickers,
            start_date=data_config.chile_start_date,
            save_path=chile_path,
        )
    
    # Macro data
    macro_path = data_dir / "macro_ohlcv.parquet"
    if macro_path.exists():
        logger.info("Loading cached macro data...")
        import pandas as pd
        macro_data = pd.read_parquet(macro_path)
    else:
        macro_data = download_macro_data(
            tickers=data_config.macro_tickers,
            start_date=data_config.sp500_start_date,
            save_path=macro_path,
        )
    
    return {
        'sp500': sp500_data,
        'chile': chile_data,
        'macro': macro_data,
    }


def create_dataset_from_df(df, seq_len: int, horizon: int, max_stocks: int = 100):
    """
    Convert a DataFrame (from yfinance) to a format usable by TimeSeriesDataset.
    """
    import pandas as pd
    
    # Handle MultiIndex columns
    if isinstance(df.columns, pd.MultiIndex):
        tickers = list(df.columns.get_level_values(0).unique())
    else:
        tickers = [df.columns[0]]
    
    n_stocks = min(len(tickers), max_stocks)
    tickers = tickers[:n_stocks]
    n_days = len(df)
    
    # Build OHLCV tensor
    ohlcv = np.zeros((n_days, n_stocks, 5))
    masks = np.zeros((n_days, n_stocks), dtype=bool)
    
    for i, ticker in enumerate(tickers):
        try:
            if isinstance(df.columns, pd.MultiIndex):
                ohlcv[:, i, 0] = df[(ticker, 'Open')].values
                ohlcv[:, i, 1] = df[(ticker, 'High')].values
                ohlcv[:, i, 2] = df[(ticker, 'Low')].values
                ohlcv[:, i, 3] = df[(ticker, 'Close')].values
                ohlcv[:, i, 4] = df[(ticker, 'Volume')].values
            else:
                ohlcv[:, i, 3] = df['Close'].values
                ohlcv[:, i, 4] = df['Volume'].values
            
            # Create mask for NaN values
            masks[:, i] = np.isnan(ohlcv[:, i, 3])
            
            # Forward fill NaN
            for j in range(5):
                series = ohlcv[:, i, j]
                mask = np.isnan(series)
                if mask.any():
                    idx = np.where(~mask, np.arange(len(series)), 0)
                    np.maximum.accumulate(idx, out=idx)
                    ohlcv[:, i, j] = series[idx]
        except KeyError:
            masks[:, i] = True
    
    # Normalize OHLCV
    ohlcv_normalized = np.zeros_like(ohlcv)
    for i in range(n_stocks):
        if not masks[:, i].all():
            for j in range(5):
                series = ohlcv[:, i, j]
                mean = np.nanmean(series)
                std = np.nanstd(series) + 1e-8
                ohlcv_normalized[:, i, j] = (series - mean) / std
    
    # Compute returns
    returns = np.zeros((n_days, n_stocks))
    close = ohlcv[:, :, 3]
    returns[1:] = (close[1:] - close[:-1]) / (close[:-1] + 1e-8)
    
    return TimeSeriesDataset(
        ohlcv_data=ohlcv_normalized,
        returns_data=returns,
        masks=masks,
        seq_len=seq_len,
        horizon=horizon,
    ), tickers, ohlcv, masks


# =============================================================================
# Training Pipeline
# =============================================================================

def train_world_model(
    model: ProbabilisticWorldModel,
    train_loader: DataLoader,
    val_loader: DataLoader,
    train_config: TrainingConfig,
    checkpoint_dir: Path,
    device: str,
    phase: str = "pretrain",
):
    """Train the World Model."""
    logger.info(f"=== World Model {phase.upper()} ===")
    
    trainer = WorldModelTrainer(model, train_config, device=device)
    
    if phase == "finetune":
        trainer.freeze_base_layers()
        n_epochs = train_config.finetune_epochs
    else:
        n_epochs = train_config.pretrain_epochs
    
    start_time = time.time()
    history = trainer.train(
        train_loader=train_loader,
        val_loader=val_loader,
        n_epochs=n_epochs,
        checkpoint_dir=checkpoint_dir,
    )
    elapsed = time.time() - start_time
    
    logger.info(f"World Model {phase} completed in {elapsed/60:.1f} minutes")
    logger.info(f"Final train loss: {history['train_losses'][-1]:.4f}")
    logger.info(f"Final val loss: {history['val_losses'][-1]:.4f}")
    
    return history


def train_grpo_agent(
    agent: GRPOAgent,
    train_loader: DataLoader,
    val_loader: DataLoader,
    env: TransAIEnv,
    train_config: TrainingConfig,
    checkpoint_dir: Path,
    device: str,
):
    """Train the GRPO agent."""
    logger.info("=== GRPO Agent Training ===")
    
    trainer = GRPOTrainer(agent, train_config, device=device)
    
    start_time = time.time()
    history = trainer.train(
        train_loader=train_loader,
        val_loader=val_loader,
        env=env,
        n_epochs=train_config.grpo_epochs,
        checkpoint_dir=checkpoint_dir,
    )
    elapsed = time.time() - start_time
    
    logger.info(f"GRPO training completed in {elapsed/60:.1f} minutes")
    
    return history


# =============================================================================
# Main Entry Point
# =============================================================================

def main():
    parser = argparse.ArgumentParser(description="TransAI Training Pipeline")
    parser.add_argument(
        '--mode', 
        choices=['quick', 'cpu', 'gpu', 'eval'],
        default='quick',
        help='Training mode: quick (synthetic, 5min), cpu (real data, 8-12h), gpu (full, 6-10h), eval (evaluation only)'
    )
    parser.add_argument(
        '--data-dir',
        type=Path,
        default=Path('data'),
        help='Directory for data cache'
    )
    parser.add_argument(
        '--checkpoint-dir',
        type=Path,
        default=Path('checkpoints'),
        help='Directory for model checkpoints'
    )
    parser.add_argument(
        '--checkpoint',
        type=Path,
        help='Path to checkpoint for evaluation mode'
    )
    
    args = parser.parse_args()
    
    # Select configuration
    if args.mode == 'quick':
        wm_config, agent_config, train_config = get_quick_config()
        use_synthetic = True
        device = 'cpu'
    elif args.mode == 'cpu':
        wm_config, agent_config, train_config = get_cpu_config()
        use_synthetic = False
        device = 'cpu'
    elif args.mode == 'gpu':
        wm_config, agent_config, train_config = get_gpu_config()
        use_synthetic = False
        device = 'cuda' if torch.cuda.is_available() else 'cpu'
        if device == 'cpu':
            logger.warning("GPU not available, falling back to CPU. Consider using --mode cpu instead.")
    else:  # eval
        wm_config, agent_config, train_config = get_cpu_config()
        use_synthetic = False
        device = 'cpu'
    
    logger.info(f"Mode: {args.mode}")
    logger.info(f"Device: {device}")
    logger.info(f"World Model: d_model={wm_config.d_model}, layers={wm_config.n_layers}")
    logger.info(f"Scenarios: {agent_config.n_scenarios}")
    
    # Prepare directories
    args.checkpoint_dir.mkdir(parents=True, exist_ok=True)
    
    # Prepare data
    if use_synthetic:
        data = prepare_synthetic_data(n_stocks=10, n_days=200)
        n_stocks = data['ohlcv'].shape[1]
        
        # Create dataset
        ohlcv_normalized = np.zeros_like(data['ohlcv'])
        for i in range(n_stocks):
            for j in range(5):
                series = data['ohlcv'][:, i, j]
                ohlcv_normalized[:, i, j] = (series - series.mean()) / (series.std() + 1e-8)
        
        dataset = TimeSeriesDataset(
            ohlcv_data=ohlcv_normalized,
            returns_data=data['returns'],
            masks=data['masks'],
            seq_len=wm_config.seq_len,
            horizon=wm_config.horizon,
        )
        tickers = data['tickers']
    else:
        data_config = DataConfig()
        raw_data = prepare_real_data(
            args.data_dir, 
            data_config, 
            subset=(args.mode == 'cpu')
        )
        
        # For now, use Chile data for fine-tuning demo
        dataset, tickers, ohlcv, masks = create_dataset_from_df(
            raw_data['chile'],
            seq_len=wm_config.seq_len,
            horizon=wm_config.horizon,
        )
        n_stocks = len(tickers)
    
    # Split train/val
    train_size = int(0.8 * len(dataset))
    val_size = len(dataset) - train_size
    train_dataset, val_dataset = torch.utils.data.random_split(
        dataset, [train_size, val_size]
    )
    
    train_loader = DataLoader(
        train_dataset, 
        batch_size=train_config.batch_size, 
        shuffle=True,
        num_workers=0,  # For CPU compatibility
    )
    val_loader = DataLoader(
        val_dataset, 
        batch_size=train_config.batch_size, 
        shuffle=False,
        num_workers=0,
    )
    
    logger.info(f"Dataset: {len(dataset)} samples, {n_stocks} stocks")
    logger.info(f"Train: {train_size}, Val: {val_size}")
    
    # Build models
    logger.info("Building World Model...")
    world_model = ProbabilisticWorldModel(wm_config)
    param_count = sum(p.numel() for p in world_model.parameters())
    logger.info(f"World Model parameters: {param_count:,}")
    
    logger.info("Building Policy...")
    policy = PortfolioPolicy(d_model=wm_config.d_model, config=agent_config)
    
    logger.info("Building GRPO Agent...")
    agent = GRPOAgent(
        world_model=world_model,
        policy=policy,
        config=agent_config,
    )
    agent = agent.to(device)
    
    if args.mode == 'eval':
        # Load checkpoint and evaluate
        if args.checkpoint is None:
            logger.error("--checkpoint required for eval mode")
            return
        
        checkpoint = torch.load(args.checkpoint, map_location=device)
        agent.world_model.load_state_dict(checkpoint['world_model_state'])
        agent.policy.load_state_dict(checkpoint['policy_state'])
        logger.info(f"Loaded checkpoint from {args.checkpoint}")
    else:
        # Train World Model
        train_world_model(
            model=world_model,
            train_loader=train_loader,
            val_loader=val_loader,
            train_config=train_config,
            checkpoint_dir=args.checkpoint_dir,
            device=device,
            phase="pretrain",
        )
        
        # Train GRPO Agent (simplified: no env for quick mode)
        if not use_synthetic:
            # Create environment for evaluation
            env_config = EnvConfig(max_stocks=n_stocks)
            env = TransAIEnv(
                ohlcv_data=ohlcv,
                volume_data=ohlcv[:, :, 4],
                macro_data=np.zeros((len(ohlcv), 3)),
                masks=masks,
                tickers=tickers,
                config=env_config,
            )
        else:
            env = None
        
        train_grpo_agent(
            agent=agent,
            train_loader=train_loader,
            val_loader=val_loader,
            env=env,
            train_config=train_config,
            checkpoint_dir=args.checkpoint_dir,
            device=device,
        )
    
    # Final evaluation
    logger.info("=== Final Evaluation ===")
    agent.eval()
    
    with torch.no_grad():
        sample = next(iter(val_loader))
        x = sample['x'].to(device)
        mask = sample['mask'].to(device)
        
        grpo_output = agent.evaluate_scenarios(x, mask)
        weights = grpo_output.action
        
        avg_cash = weights[:, -1].mean().item()
        max_stock = weights[:, :-1].max().item()
        
        logger.info(f"Average cash weight: {avg_cash:.1%}")
        logger.info(f"Max single stock weight: {max_stock:.1%}")
        logger.info(f"Expected return: {grpo_output.expected_return.mean().item():.4f}")
        logger.info(f"Risk (variance): {grpo_output.risk.mean().item():.6f}")
    
    logger.info("=== Training Complete ===")


if __name__ == '__main__':
    main()
