"""
Probabilistic Transformer World Model for TransAI.

This is the "Simulator" in the Model-Based RL framework.
Instead of predicting prices directly, it predicts DISTRIBUTIONS
of future market states.

Key Design Decisions:
1. Shared Weights: Same weights process each stock (permutation invariant)
2. Cross-Attention: Stocks "observe" each other for correlation learning
3. Padding Mask: Supports variable number of stocks (NOT causal like LLMs)
4. Probabilistic Output: Returns (μ, σ) for GRPO scenario sampling

The architecture is inspired by PatchTST but adapted for multi-asset portfolios.
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Tuple, Optional
import math

from transai.config import WorldModelConfig
from transai.models.world_model.heads import GaussianHead, QuantileHead


class PositionalEncoding(nn.Module):
    """
    Standard sinusoidal positional encoding for time series.
    """
    
    def __init__(self, d_model: int, max_len: int = 5000, dropout: float = 0.1):
        super().__init__()
        self.dropout = nn.Dropout(p=dropout)
        
        position = torch.arange(max_len).unsqueeze(1)
        div_term = torch.exp(
            torch.arange(0, d_model, 2) * (-math.log(10000.0) / d_model)
        )
        
        pe = torch.zeros(max_len, 1, d_model)
        pe[:, 0, 0::2] = torch.sin(position * div_term)
        pe[:, 0, 1::2] = torch.cos(position * div_term)
        
        self.register_buffer('pe', pe)
    
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            x: [seq_len, batch, d_model]
        """
        x = x + self.pe[:x.size(0)]
        return self.dropout(x)


class RevIN(nn.Module):
    """
    Reversible Instance Normalization.
    
    Handles distribution shift between training and inference.
    Normalizes input, processes it, then denormalizes output.
    
    Reference: https://arxiv.org/abs/2110.06954
    """
    
    def __init__(self, n_features: int, eps: float = 1e-5, affine: bool = True):
        super().__init__()
        self.eps = eps
        self.affine = affine
        
        if affine:
            self.gamma = nn.Parameter(torch.ones(1, 1, n_features))
            self.beta = nn.Parameter(torch.zeros(1, 1, n_features))
    
    def forward(
        self,
        x: torch.Tensor,
        mode: str = 'norm',
        stats: Optional[Tuple[torch.Tensor, torch.Tensor]] = None,
    ) -> Tuple[torch.Tensor, Optional[Tuple]]:
        """
        Args:
            x: [batch, seq_len, n_features]
            mode: 'norm' for normalization, 'denorm' for denormalization
            stats: (mean, std) for denormalization
            
        Returns:
            Normalized/denormalized tensor and stats
        """
        if mode == 'norm':
            # Compute instance statistics
            mean = x.mean(dim=1, keepdim=True)
            std = x.std(dim=1, keepdim=True) + self.eps
            
            x = (x - mean) / std
            
            if self.affine:
                x = x * self.gamma + self.beta
            
            return x, (mean, std)
        
        elif mode == 'denorm':
            mean, std = stats
            
            if self.affine:
                x = (x - self.beta) / self.gamma
            
            x = x * std + mean
            
            return x, None


class PatchEmbedding(nn.Module):
    """
    Convert time series to patches (PatchTST-style).
    
    Groups consecutive time steps into patches for:
    1. Computational efficiency (fewer tokens)
    2. Better local pattern capture
    """
    
    def __init__(
        self,
        n_features: int,
        d_model: int,
        patch_len: int = 16,
        stride: int = 8,
    ):
        super().__init__()
        self.patch_len = patch_len
        self.stride = stride
        
        # Project patch to model dimension
        self.projection = nn.Linear(patch_len * n_features, d_model)
    
    def forward(self, x: torch.Tensor) -> torch.Tensor:
        """
        Args:
            x: [batch, seq_len, n_features]
            
        Returns:
            patches: [batch, n_patches, d_model]
        """
        batch, seq_len, n_features = x.shape
        
        # Create patches using unfold
        # [batch, n_features, seq_len] -> [batch, n_features, n_patches, patch_len]
        x = x.transpose(1, 2)
        x = x.unfold(dimension=-1, size=self.patch_len, step=self.stride)
        
        # [batch, n_features, n_patches, patch_len] -> [batch, n_patches, n_features * patch_len]
        n_patches = x.size(2)
        x = x.permute(0, 2, 1, 3).reshape(batch, n_patches, -1)
        
        # Project to model dimension
        x = self.projection(x)
        
        return x


class TransformerEncoderBlock(nn.Module):
    """
    Single Transformer encoder block with pre-norm.
    """
    
    def __init__(
        self,
        d_model: int,
        n_heads: int,
        d_ff: int,
        dropout: float = 0.1,
    ):
        super().__init__()
        
        self.self_attn = nn.MultiheadAttention(
            d_model, n_heads, dropout=dropout, batch_first=True
        )
        
        self.ff = nn.Sequential(
            nn.Linear(d_model, d_ff),
            nn.GELU(),
            nn.Dropout(dropout),
            nn.Linear(d_ff, d_model),
            nn.Dropout(dropout),
        )
        
        self.norm1 = nn.LayerNorm(d_model)
        self.norm2 = nn.LayerNorm(d_model)
        self.dropout = nn.Dropout(dropout)
    
    def forward(
        self,
        x: torch.Tensor,
        key_padding_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Args:
            x: [batch, seq_len, d_model]
            key_padding_mask: [batch, seq_len] True = ignore
            
        Returns:
            [batch, seq_len, d_model]
        """
        # Self attention with residual
        normed = self.norm1(x)
        attn_out, _ = self.self_attn(
            normed, normed, normed,
            key_padding_mask=key_padding_mask,
        )
        x = x + self.dropout(attn_out)
        
        # Feed-forward with residual
        x = x + self.ff(self.norm2(x))
        
        return x


class CrossStockAttention(nn.Module):
    """
    Attention mechanism that allows stocks to "observe" each other.
    
    This is CRITICAL for learning correlations between assets.
    When Apple falls, does Microsoft typically follow?
    
    Unlike temporal attention (within a stock's history),
    this enables cross-sectional attention (across stocks).
    """
    
    def __init__(
        self,
        d_model: int,
        n_heads: int,
        dropout: float = 0.1,
    ):
        super().__init__()
        
        self.cross_attn = nn.MultiheadAttention(
            d_model, n_heads, dropout=dropout, batch_first=True
        )
        
        self.norm = nn.LayerNorm(d_model)
        self.dropout = nn.Dropout(dropout)
    
    def forward(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Args:
            x: [batch, n_stocks, d_model] (stock representations)
            stock_mask: [batch, n_stocks] True = stock doesn't exist
            
        Returns:
            [batch, n_stocks, d_model]
        """
        normed = self.norm(x)
        attn_out, _ = self.cross_attn(
            normed, normed, normed,
            key_padding_mask=stock_mask,
        )
        return x + self.dropout(attn_out)


class ProbabilisticWorldModel(nn.Module):
    """
    The Probabilistic Transformer World Model.
    
    This is the "brain" that imagines possible futures.
    
    Architecture:
    1. RevIN: Normalize each stock's time series
    2. Patch Embedding: Convert to patches (shared weights for all stocks)
    3. Temporal Encoder: Process each stock's history independently
    4. Cross-Stock Attention: Stocks observe each other for correlations
    5. Probabilistic Head: Output (μ, σ) or quantiles
    
    Key Features:
    - SHARED WEIGHTS across all stocks (permutation invariant)
    - PADDING MASK for variable number of stocks
    - DISTRIBUTIONAL output for GRPO scenario sampling
    """
    
    def __init__(self, config: WorldModelConfig):
        super().__init__()
        
        self.config = config
        
        # RevIN for distribution shift handling
        if config.use_revin:
            self.revin = RevIN(config.n_features)
        else:
            self.revin = None
        
        # Patch embedding (shared across all stocks)
        self.patch_embed = PatchEmbedding(
            n_features=config.n_features,
            d_model=config.d_model,
            patch_len=config.patch_len,
            stride=config.stride,
        )
        
        # Calculate number of patches
        self.n_patches = (config.seq_len - config.patch_len) // config.stride + 1
        
        # Positional encoding for temporal dimension
        self.pos_encoding = PositionalEncoding(
            config.d_model, max_len=self.n_patches, dropout=config.dropout
        )
        
        # Temporal encoder (processes each stock independently with shared weights)
        self.temporal_encoder = nn.ModuleList([
            TransformerEncoderBlock(
                config.d_model, config.n_heads, config.d_ff, config.dropout
            )
            for _ in range(config.n_layers)
        ])
        
        # Pool temporal dimension to get stock representation
        self.temporal_pool = nn.Linear(config.d_model * self.n_patches, config.d_model)
        
        # Cross-stock attention for correlation learning
        self.cross_stock_attn = CrossStockAttention(
            config.d_model, config.n_heads, config.dropout
        )
        
        # Probabilistic output head
        if config.output_type == "gaussian":
            self.head = GaussianHead(
                config.d_model, config.horizon, n_features=1
            )
        else:
            self.head = QuantileHead(
                config.d_model, config.horizon, n_features=1,
                quantiles=config.quantiles
            )
        
        self.output_type = config.output_type
    
    def forward(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Forward pass through the World Model.
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            stock_mask: [batch, n_stocks] True = stock doesn't exist
            
        Returns:
            If Gaussian: (mu, sigma) each [batch, n_stocks, horizon, 1]
            If Quantile: quantiles [batch, n_stocks, horizon, 1, n_quantiles]
        """
        batch, n_stocks, seq_len, n_features = x.shape
        
        # Reshape for batch processing: [batch * n_stocks, seq_len, n_features]
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        
        # Apply RevIN if enabled (normalize each stock independently)
        if self.revin is not None:
            x_flat, revin_stats = self.revin(x_flat, mode='norm')
        else:
            revin_stats = None
        
        # Patch embedding (shared weights)
        x_patches = self.patch_embed(x_flat)  # [batch * n_stocks, n_patches, d_model]
        
        # Add positional encoding
        x_patches = x_patches.transpose(0, 1)  # [n_patches, batch * n_stocks, d_model]
        x_patches = self.pos_encoding(x_patches)
        x_patches = x_patches.transpose(0, 1)  # [batch * n_stocks, n_patches, d_model]
        
        # Temporal encoder (shared weights process all stocks)
        for encoder_layer in self.temporal_encoder:
            x_patches = encoder_layer(x_patches)
        
        # Pool temporal dimension: [batch * n_stocks, n_patches * d_model]
        x_pooled = x_patches.view(batch * n_stocks, -1)
        x_pooled = self.temporal_pool(x_pooled)  # [batch * n_stocks, d_model]
        
        # Reshape back: [batch, n_stocks, d_model]
        stock_repr = x_pooled.view(batch, n_stocks, -1)
        
        # Cross-stock attention (stocks observe each other)
        stock_repr = self.cross_stock_attn(stock_repr, stock_mask)
        
        # Probabilistic head
        if self.output_type == "gaussian":
            mu, sigma = self.head(stock_repr)
            return mu, sigma
        else:
            quantiles = self.head(stock_repr)
            # Convert to Gaussian params for compatibility
            mu, sigma = self.head.to_gaussian_params(quantiles)
            return mu, sigma
    
    def predict_distribution(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.distributions.Distribution:
        """
        Get the predicted distribution for sampling.
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            stock_mask: [batch, n_stocks] True = stock doesn't exist
            
        Returns:
            Normal distribution for each stock/horizon
        """
        mu, sigma = self.forward(x, stock_mask)
        return torch.distributions.Normal(mu, sigma)
    
    def sample_scenarios(
        self,
        x: torch.Tensor,
        n_scenarios: int = 64,
        fear_factor: float = 1.0,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Sample multiple future scenarios for GRPO.
        
        This is the core of Model-Based RL: imagine N possible futures.
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            n_scenarios: Number of parallel scenarios
            fear_factor: Multiplier for sigma (inflates uncertainty)
            stock_mask: [batch, n_stocks] True = stock doesn't exist
            
        Returns:
            scenarios: [n_scenarios, batch, n_stocks, horizon, 1]
        """
        mu, sigma = self.forward(x, stock_mask)
        
        # Inflate uncertainty by fear_factor
        # This makes the agent more conservative
        adjusted_sigma = sigma * fear_factor
        
        # Sample from inflated distribution
        dist = torch.distributions.Normal(mu, adjusted_sigma)
        scenarios = dist.rsample((n_scenarios,))
        
        return scenarios
    
    def compute_entropy(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Compute entropy (uncertainty) of predictions.
        
        High entropy = high uncertainty = agent should prefer cash.
        
        Args:
            x: Market data
            stock_mask: Stock mask
            
        Returns:
            entropy: [batch, n_stocks, horizon, 1]
        """
        mu, sigma = self.forward(x, stock_mask)
        dist = torch.distributions.Normal(mu, sigma)
        return dist.entropy()
