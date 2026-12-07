"""
Configuration dataclasses for TransAI.

All hyperparameters are centralized here for easy tuning.
"""

from dataclasses import dataclass, field
from typing import List, Optional


@dataclass
class WorldModelConfig:
    """Configuration for the Probabilistic Transformer World Model."""
    
    # Architecture
    d_model: int = 128          # Embedding dimension
    n_heads: int = 8            # Number of attention heads
    n_layers: int = 3           # Number of transformer encoder layers
    d_ff: int = 512             # Feed-forward dimension
    dropout: float = 0.1        # Dropout rate
    
    # Time series
    seq_len: int = 60           # Input sequence length (trading days)
    horizon: int = 14           # Prediction horizon (trading days)
    n_features: int = 5         # OHLCV features
    
    # Patch embedding (PatchTST-style)
    patch_len: int = 16         # Patch length (~3 weeks of trading days)
    stride: int = 8             # Stride for patches (50% overlap)
    
    # Probabilistic output
    output_type: str = "gaussian"  # "gaussian" or "quantile"
    quantiles: List[float] = field(
        default_factory=lambda: [0.05, 0.25, 0.5, 0.75, 0.95]
    )
    
    # Normalization
    use_revin: bool = True      # Reversible Instance Normalization


@dataclass
class AgentConfig:
    """Configuration for the GRPO Portfolio Agent."""
    
    # GRPO parameters
    n_scenarios: int = 64       # Number of Monte Carlo scenarios
    temperature: float = 1.0    # Softmax temperature (NOT for fear)
    
    # Risk control ("Factor Miedo")
    cash_bias_k: float = 2.0    # Bias added to Cash logit before Softmax
    fear_factor: float = 1.5    # Multiplier for σ before sampling (inflates uncertainty)
    
    # Utility function (CRRA)
    risk_aversion_gamma: float = 2.0  # γ in CRRA utility: U(x) = x^(1-γ)/(1-γ)
    
    # Portfolio constraints
    max_position_weight: float = 0.25  # Maximum weight per single stock
    min_cash_weight: float = 0.0       # Minimum cash holdingv (0 = no minimum)


@dataclass
class EnvConfig:
    """Configuration for the Trading Environment."""
    
    # Stock universe
    max_stocks: int = 500       # Maximum stocks in tensor (for padding)
    
    # Transaction costs
    base_spread_bps: float = 10.0     # Base bid-ask spread in basis points
    impact_multiplier: float = 1.0    # Multiplier for square root impact model
    vix_panic_threshold: float = 40.0 # VIX level above which costs multiply
    panic_cost_multiplier: float = 5.0  # Cost multiplier during panic
    
    # Chilean market pessimism
    use_pessimistic_spread: bool = True  # Buy at High, Sell at Low
    
    # Reward function
    reward_lambda: float = 0.5  # Weight for variance penalty: R = μ - λσ²
    
    # Simulation
    initial_capital: float = 1_000_000.0  # Starting capital in USD


@dataclass
class TrainingConfig:
    """Configuration for training pipeline."""
    
    # Optimizer
    learning_rate: float = 1e-4
    weight_decay: float = 1e-5
    batch_size: int = 32
    
    # Training
    pretrain_epochs: int = 100      # Epochs for S&P 500 pre-training
    finetune_epochs: int = 50       # Epochs for Chilean fine-tuning
    grpo_epochs: int = 200          # Epochs for GRPO RL training
    
    # Early stopping
    patience: int = 10
    
    # Validation
    val_split: float = 0.1
    walk_forward_windows: int = 5   # Number of walk-forward validation windows
    
    # Auxiliary loss
    kl_divergence_weight: float = 0.1  # Weight for World Model calibration loss


@dataclass 
class DataConfig:
    """Configuration for data loading."""
    
    # S&P 500 (Pre-training)
    sp500_start_date: str = "2000-01-01"
    
    # Chile (Fine-tuning)
    chile_start_date: str = "2010-01-01"
    chile_tickers: List[str] = field(default_factory=lambda: [
        'SQM-B.SN', 'CHILE.SN', 'COPEC.SN', 'CENCOSUD.SN', 
        'BSANTANDER.SN', 'FALABELLA.SN', 'CCU.SN', 'ENELCHILE.SN',
        'COLBUN.SN', 'LTM.SN', 'CAP.SN', 'VAPORES.SN', 'CMPC.SN',
        'PARAUCO.SN', 'AGUAS-A.SN', 'ECL.SN', 'SONDA.SN', 'ILC.SN',
        'ANDINA-B.SN', 'RIPLEY.SN', 'SM-CHILE-B.SN', 'ITAUCORP.SN'
    ])
    
    # Macro indicators
    macro_tickers: List[str] = field(default_factory=lambda: [
        'HG=F',    # Copper futures
        'CLP=X',   # USD/CLP exchange rate  
        '^VIX',    # Volatility index
        '^IRX'     # 13-week Treasury Bill
    ])
    
    # Preprocessing
    rolling_window: int = 20    # Window for rolling z-score normalization
