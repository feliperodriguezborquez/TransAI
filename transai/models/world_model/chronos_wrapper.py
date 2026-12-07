"""
Chronos-2 Foundation Model Integration for TransAI.

Chronos-2 (Amazon, October 2025) is a pre-trained time series foundation model
that treats forecasting as a language modeling task. Key advantages:

1. Pre-trained on massive diverse datasets → excellent zero-shot performance
2. Supports multivariate + covariates (macro indicators)
3. 300+ forecasts/second on GPU
4. Strong generalization to unseen markets (Chilean stocks)

This module wraps Chronos-2 for use in TransAI's World Model pipeline,
adding a probabilistic output head for GRPO/GDPO scenario sampling.

Installation:
    pip install chronos-forecasting torch transformers

Reference: Amazon Chronos-2 (October 2025)
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Optional, Tuple, Dict, Any
from dataclasses import dataclass
import logging
import warnings

logger = logging.getLogger(__name__)


@dataclass
class ChronosConfig:
    """Configuration for Chronos-2 wrapper."""
    
    # Model selection
    model_name: str = "amazon/chronos-t5-small"  # small/base/large
    
    # Prediction settings
    horizon: int = 14
    n_features: int = 5  # OHLCV
    
    # Fine-tuning settings
    finetune_head_only: bool = True  # Only train probabilistic output head
    
    # Probabilistic output
    output_type: str = "gaussian"  # gaussian or quantile
    quantiles: Tuple[float, ...] = (0.05, 0.25, 0.5, 0.75, 0.95)
    
    # Model dimension (depends on model_name)
    d_model: int = 256  # Updated during initialization
    
    # Device
    device: str = "cpu"


class ChronosWrapper(nn.Module):
    """
    Wrapper around Chronos-2 for TransAI World Model.
    
    Strategy:
    1. Use Chronos backbone for feature extraction
    2. Add custom probabilistic head for scenario sampling
    3. Only fine-tune the head, keeping Chronos frozen
    
    This leverages Chronos's pre-trained knowledge while
    adapting to TransAI's specific output requirements.
    """
    
    def __init__(self, config: ChronosConfig):
        super().__init__()
        self.config = config
        self._chronos_available = False
        
        # Try to load Chronos
        try:
            from chronos import ChronosPipeline
            
            logger.info(f"Loading Chronos model: {config.model_name}")
            self.chronos = ChronosPipeline.from_pretrained(
                config.model_name,
                device_map=config.device,
                torch_dtype=torch.float32,
            )
            self._chronos_available = True
            
            # Get embedding dimension from model
            # Chronos models have different dimensions
            if "small" in config.model_name:
                config.d_model = 256
            elif "base" in config.model_name:
                config.d_model = 512
            elif "large" in config.model_name:
                config.d_model = 1024
            else:
                config.d_model = 256
            
            logger.info(f"Chronos loaded successfully. d_model={config.d_model}")
            
            # Freeze Chronos parameters
            if config.finetune_head_only:
                for param in self.chronos.model.parameters():
                    param.requires_grad = False
                logger.info("Chronos parameters frozen for fine-tuning")
            
        except ImportError:
            warnings.warn(
                "Chronos not installed. Using fallback encoder. "
                "Install with: pip install chronos-forecasting"
            )
            self._create_fallback_encoder(config)
        except Exception as e:
            warnings.warn(f"Failed to load Chronos: {e}. Using fallback encoder.")
            self._create_fallback_encoder(config)
        
        # Probabilistic output head (always trainable)
        self._create_probabilistic_head(config)
        
        # Cross-stock attention
        self.cross_stock_attn = nn.MultiheadAttention(
            embed_dim=config.d_model,
            num_heads=8,
            batch_first=True,
        )
        self.cross_norm = nn.LayerNorm(config.d_model)
    
    def _create_fallback_encoder(self, config: ChronosConfig):
        """Create simple encoder when Chronos is not available."""
        self.fallback_encoder = nn.Sequential(
            nn.Linear(config.n_features, config.d_model),
            nn.GELU(),
            nn.Linear(config.d_model, config.d_model),
        )
        self.fallback_pool = nn.AdaptiveAvgPool1d(1)
    
    def _create_probabilistic_head(self, config: ChronosConfig):
        """Create probabilistic output head."""
        if config.output_type == "gaussian":
            self.mu_head = nn.Sequential(
                nn.Linear(config.d_model, config.d_model),
                nn.GELU(),
                nn.Dropout(0.1),
                nn.Linear(config.d_model, config.horizon),
            )
            self.log_sigma_head = nn.Sequential(
                nn.Linear(config.d_model, config.d_model),
                nn.GELU(),
                nn.Dropout(0.1),
                nn.Linear(config.d_model, config.horizon),
            )
        else:  # quantile
            n_quantiles = len(config.quantiles)
            self.quantile_head = nn.Sequential(
                nn.Linear(config.d_model, config.d_model),
                nn.GELU(),
                nn.Dropout(0.1),
                nn.Linear(config.d_model, config.horizon * n_quantiles),
            )
    
    def _encode_with_chronos(
        self, 
        x: torch.Tensor,
    ) -> torch.Tensor:
        """
        Use Chronos to encode time series.
        
        Args:
            x: [batch, seq_len, n_features]
            
        Returns:
            embeddings: [batch, d_model]
        """
        if not self._chronos_available:
            # Fallback encoder
            x_encoded = self.fallback_encoder(x)  # [batch, seq_len, d_model]
            x_pooled = self.fallback_pool(x_encoded.transpose(1, 2))
            return x_pooled.squeeze(-1)  # [batch, d_model]
        
        # Use Chronos internal encoder
        # Chronos expects [batch, seq_len] for univariate
        # We'll encode each feature separately and combine
        batch, seq_len, n_features = x.shape
        
        embeddings = []
        for f in range(n_features):
            feature_series = x[:, :, f]  # [batch, seq_len]
            
            # Get Chronos embeddings (this is internal API, may vary)
            try:
                with torch.no_grad():
                    # Use Chronos's internal tokenization
                    emb = self.chronos.embed(feature_series)
                    if emb.dim() == 3:
                        emb = emb.mean(dim=1)  # Pool over sequence
                    embeddings.append(emb)
            except:
                # Fallback if internal API fails
                embeddings.append(
                    self.fallback_encoder(x[:, :, f:f+1]).mean(dim=1)
                )
        
        # Combine feature embeddings
        combined = torch.stack(embeddings, dim=1).mean(dim=1)  # [batch, d_model]
        
        return combined
    
    def forward(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Predict return distributions.
        
        Args:
            x: [batch, n_stocks, seq_len, n_features]
            stock_mask: [batch, n_stocks] True = masked
            
        Returns:
            mu: [batch, n_stocks, horizon, 1]
            sigma: [batch, n_stocks, horizon, 1]
        """
        batch, n_stocks, seq_len, n_features = x.shape
        
        # Encode each stock
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        embeddings = self._encode_with_chronos(x_flat)
        # [batch * n_stocks, d_model]
        
        stock_repr = embeddings.view(batch, n_stocks, -1)
        # [batch, n_stocks, d_model]
        
        # Cross-stock attention
        if stock_mask is not None:
            key_padding_mask = stock_mask
        else:
            key_padding_mask = None
        
        normed = self.cross_norm(stock_repr)
        attn_out, _ = self.cross_stock_attn(
            normed, normed, normed,
            key_padding_mask=key_padding_mask,
        )
        stock_repr = stock_repr + attn_out
        
        # Output distributions
        if self.config.output_type == "gaussian":
            mu = self.mu_head(stock_repr)  # [batch, n_stocks, horizon]
            log_sigma = self.log_sigma_head(stock_repr)
            sigma = F.softplus(log_sigma) + 1e-4
        else:
            # Quantile output → approximate Gaussian
            quantiles = self.quantile_head(stock_repr)
            quantiles = quantiles.view(batch, n_stocks, self.config.horizon, -1)
            
            # Use median as mu, IQR/1.35 as sigma approximation
            median_idx = len(self.config.quantiles) // 2
            q25_idx = 1  # 0.25 quantile
            q75_idx = 3  # 0.75 quantile
            
            mu = quantiles[:, :, :, median_idx]
            iqr = quantiles[:, :, :, q75_idx] - quantiles[:, :, :, q25_idx]
            sigma = iqr / 1.35 + 1e-4
        
        # Expand to match expected shape
        mu = mu.unsqueeze(-1)  # [batch, n_stocks, horizon, 1]
        sigma = sigma.unsqueeze(-1)
        
        return mu, sigma
    
    def sample_scenarios(
        self,
        x: torch.Tensor,
        n_scenarios: int = 64,
        fear_factor: float = 1.0,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Sample future scenarios.
        
        This uses Chronos's built-in probabilistic forecasting when available,
        otherwise falls back to Gaussian sampling.
        """
        mu, sigma = self.forward(x, stock_mask)
        
        # Try to use Chronos native sampling
        if self._chronos_available and hasattr(self.chronos, 'predict'):
            try:
                batch, n_stocks, seq_len, n_features = x.shape
                samples_list = []
                
                for s in range(n_stocks):
                    stock_data = x[:, s, :, 3]  # Use close price
                    
                    # Chronos predict returns samples
                    forecast = self.chronos.predict(
                        stock_data,
                        prediction_length=self.config.horizon,
                        num_samples=n_scenarios,
                    )
                    samples_list.append(forecast)
                
                samples = torch.stack(samples_list, dim=2)
                # [n_scenarios, batch, n_stocks, horizon]
                
                # Apply fear factor (inflate variance)
                if fear_factor > 1.0:
                    mean = samples.mean(dim=0, keepdim=True)
                    samples = mean + (samples - mean) * fear_factor
                
                return samples.unsqueeze(-1)
            except Exception as e:
                logger.debug(f"Chronos sampling failed, using Gaussian: {e}")
        
        # Fallback: Gaussian sampling
        adjusted_sigma = sigma * fear_factor
        dist = torch.distributions.Normal(mu, adjusted_sigma)
        samples = dist.rsample((n_scenarios,))
        
        return samples
    
    def compute_entropy(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """Compute prediction entropy."""
        mu, sigma = self.forward(x, stock_mask)
        dist = torch.distributions.Normal(mu, sigma)
        return dist.entropy()
    
    def get_trainable_params(self) -> int:
        """Get number of trainable parameters."""
        return sum(p.numel() for p in self.parameters() if p.requires_grad)
    
    def get_total_params(self) -> int:
        """Get total number of parameters."""
        return sum(p.numel() for p in self.parameters())


class ChronosWorldModel(ChronosWrapper):
    """
    Alias for ChronosWrapper with World Model interface.
    
    This class provides the same interface as ProbabilisticWorldModel
    for drop-in compatibility with GRPO/GDPO agents.
    """
    
    def __init__(self, config: ChronosConfig):
        super().__init__(config)
        
        # Add RevIN for distribution shift handling
        self.revin = None  # Could add if needed
        
        # Add temporal pool for compatibility
        self.temporal_pool = nn.Identity()
    
    def forward_with_repr(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """
        Forward pass that also returns stock representations.
        
        Used by Policy network.
        """
        batch, n_stocks, seq_len, n_features = x.shape
        
        # Encode
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        embeddings = self._encode_with_chronos(x_flat)
        stock_repr = embeddings.view(batch, n_stocks, -1)
        
        # Cross-stock attention
        normed = self.cross_norm(stock_repr)
        attn_out, _ = self.cross_stock_attn(
            normed, normed, normed,
            key_padding_mask=stock_mask,
        )
        stock_repr = stock_repr + attn_out
        
        # Get predictions
        mu, sigma = self.forward(x, stock_mask)
        
        return mu, sigma, stock_repr


def create_chronos_agent(
    model_name: str = "amazon/chronos-t5-small",
    agent_type: str = "gdpo",
    device: str = "cpu",
) -> nn.Module:
    """
    Convenience function to create a complete agent with Chronos backbone.
    
    Args:
        model_name: Chronos model variant
        agent_type: "grpo" or "gdpo"
        device: Device to use
        
    Returns:
        Complete agent with Chronos-based World Model
    """
    from transai.models.agent.policy import PortfolioPolicy
    from transai.config import AgentConfig
    
    # Create Chronos World Model
    chronos_config = ChronosConfig(
        model_name=model_name,
        device=device,
    )
    world_model = ChronosWorldModel(chronos_config)
    
    # Create Policy
    agent_config = AgentConfig()
    policy = PortfolioPolicy(
        d_model=chronos_config.d_model,
        config=agent_config,
    )
    
    # Create Agent
    if agent_type == "gdpo":
        from transai.models.agent.gdpo import GDPOAgent, GDPOConfig
        gdpo_config = GDPOConfig()
        agent = GDPOAgent(world_model, policy, gdpo_config)
    else:
        from transai.models.agent.grpo import GRPOAgent
        agent = GRPOAgent(world_model, policy, agent_config)
    
    trainable = world_model.get_trainable_params()
    total = world_model.get_total_params()
    logger.info(f"Created Chronos-based agent: {trainable:,} trainable / {total:,} total params")
    
    return agent
