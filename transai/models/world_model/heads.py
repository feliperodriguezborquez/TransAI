"""
Probabilistic output heads for the World Model.

These heads convert transformer encoder output to distribution parameters.
Key: We output parameters of a distribution, NOT point predictions.
This is critical for GRPO which samples scenarios from these distributions.
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Tuple, List


class GaussianHead(nn.Module):
    """
    Output head that produces Gaussian distribution parameters (μ, σ).
    
    The agent will sample from Normal(μ, σ) during GRPO planning.
    
    Architecture:
        encoder_output -> Linear -> (mu, log_sigma)
        sigma = softplus(log_sigma) + epsilon
    
    Using log_sigma and softplus ensures σ > 0 always.
    """
    
    def __init__(
        self,
        d_model: int,
        horizon: int,
        n_features: int = 1,
        min_sigma: float = 1e-6,
    ):
        """
        Args:
            d_model: Dimension of encoder output
            horizon: Prediction horizon (how many future steps)
            n_features: Number of output features (usually 1 for price)
            min_sigma: Minimum sigma to prevent collapse
        """
        super().__init__()
        
        self.horizon = horizon
        self.n_features = n_features
        self.min_sigma = min_sigma
        
        output_dim = horizon * n_features
        
        # Separate heads for mean and variance
        self.mu_head = nn.Linear(d_model, output_dim)
        self.log_sigma_head = nn.Linear(d_model, output_dim)
        
        # Initialize log_sigma to produce reasonable initial sigma
        nn.init.constant_(self.log_sigma_head.bias, -1.0)
    
    def forward(
        self,
        x: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Compute distribution parameters.
        
        Args:
            x: Encoder output [batch, n_stocks, d_model]
            
        Returns:
            mu: Mean predictions [batch, n_stocks, horizon, n_features]
            sigma: Std predictions [batch, n_stocks, horizon, n_features]
        """
        batch, n_stocks, d_model = x.shape
        
        # Get raw outputs
        mu = self.mu_head(x)  # [batch, n_stocks, horizon * n_features]
        log_sigma = self.log_sigma_head(x)
        
        # Ensure positive sigma using softplus + minimum
        sigma = F.softplus(log_sigma) + self.min_sigma
        
        # Reshape to [batch, n_stocks, horizon, n_features]
        mu = mu.view(batch, n_stocks, self.horizon, self.n_features)
        sigma = sigma.view(batch, n_stocks, self.horizon, self.n_features)
        
        return mu, sigma
    
    def sample(
        self,
        mu: torch.Tensor,
        sigma: torch.Tensor,
        n_samples: int = 64,
        fear_factor: float = 1.0,
    ) -> torch.Tensor:
        """
        Sample scenarios from the predicted distribution.
        
        This is used by GRPO to generate parallel "what-if" scenarios.
        
        Args:
            mu: Mean [batch, n_stocks, horizon, n_features]
            sigma: Std [batch, n_stocks, horizon, n_features]
            n_samples: Number of scenarios to sample
            fear_factor: Multiplier for sigma (inflates uncertainty)
            
        Returns:
            samples: [n_samples, batch, n_stocks, horizon, n_features]
        """
        # Apply fear factor to inflate uncertainty
        # This makes the agent more risk-averse
        adjusted_sigma = sigma * fear_factor
        
        # Create distribution
        dist = torch.distributions.Normal(mu, adjusted_sigma)
        
        # Sample scenarios
        samples = dist.rsample((n_samples,))  # rsample for reparameterization
        
        return samples


class QuantileHead(nn.Module):
    """
    Output head that produces quantile predictions.
    
    Instead of assuming Gaussian, we directly predict multiple quantiles.
    This captures fat tails (crashes/rallies) that Normal misses.
    
    Quantiles: [0.05, 0.25, 0.5, 0.75, 0.95] capture the full distribution.
    """
    
    def __init__(
        self,
        d_model: int,
        horizon: int,
        n_features: int = 1,
        quantiles: List[float] = None,
    ):
        """
        Args:
            d_model: Dimension of encoder output
            horizon: Prediction horizon
            n_features: Number of output features
            quantiles: List of quantiles to predict
        """
        super().__init__()
        
        if quantiles is None:
            quantiles = [0.05, 0.25, 0.5, 0.75, 0.95]
        
        self.quantiles = quantiles
        self.n_quantiles = len(quantiles)
        self.horizon = horizon
        self.n_features = n_features
        
        output_dim = horizon * n_features * self.n_quantiles
        
        self.quantile_head = nn.Linear(d_model, output_dim)
    
    def forward(
        self,
        x: torch.Tensor,
    ) -> torch.Tensor:
        """
        Compute quantile predictions.
        
        Args:
            x: Encoder output [batch, n_stocks, d_model]
            
        Returns:
            quantiles: [batch, n_stocks, horizon, n_features, n_quantiles]
        """
        batch, n_stocks, d_model = x.shape
        
        out = self.quantile_head(x)
        out = out.view(
            batch, n_stocks, self.horizon, self.n_features, self.n_quantiles
        )
        
        return out
    
    def to_gaussian_params(
        self,
        quantiles: torch.Tensor,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Convert quantiles to approximate Gaussian parameters.
        
        Uses median as mean and IQR/1.35 as sigma estimate.
        
        Args:
            quantiles: [batch, n_stocks, horizon, n_features, n_quantiles]
            
        Returns:
            (mu, sigma): Approximate Gaussian parameters
        """
        # Median (0.5 quantile) as mean
        median_idx = self.quantiles.index(0.5) if 0.5 in self.quantiles else 2
        mu = quantiles[..., median_idx]
        
        # IQR (0.75 - 0.25) / 1.35 as sigma estimate for normal
        if 0.25 in self.quantiles and 0.75 in self.quantiles:
            q25_idx = self.quantiles.index(0.25)
            q75_idx = self.quantiles.index(0.75)
            iqr = quantiles[..., q75_idx] - quantiles[..., q25_idx]
            sigma = iqr / 1.35
        else:
            # Fallback: use 0.95 - 0.05 range / 3.3 (approx ±2 sigma)
            sigma = (quantiles[..., -1] - quantiles[..., 0]) / 3.3
        
        sigma = sigma.clamp(min=1e-6)
        
        return mu, sigma
    
    def sample(
        self,
        quantiles: torch.Tensor,
        n_samples: int = 64,
        fear_factor: float = 1.0,
    ) -> torch.Tensor:
        """
        Sample from quantile distribution using linear interpolation.
        
        Args:
            quantiles: [batch, n_stocks, horizon, n_features, n_quantiles]
            n_samples: Number of scenarios
            fear_factor: Inflates the spread of quantiles
            
        Returns:
            samples: [n_samples, batch, n_stocks, horizon, n_features]
        """
        # Apply fear factor by widening the quantile spread
        median_idx = self.quantiles.index(0.5) if 0.5 in self.quantiles else 2
        median = quantiles[..., median_idx:median_idx+1]
        
        # Expand around median
        adjusted_quantiles = median + (quantiles - median) * fear_factor
        
        # Sample random probabilities
        batch, n_stocks, horizon, n_features, n_q = adjusted_quantiles.shape
        uniform_samples = torch.rand(
            n_samples, batch, n_stocks, horizon, n_features,
            device=quantiles.device
        )
        
        # Linear interpolation between quantiles
        quantile_levels = torch.tensor(
            self.quantiles, device=quantiles.device
        ).view(1, 1, 1, 1, 1, -1)
        
        # Find which quantile bucket each sample falls into
        # This is a simplified version; proper implementation uses binary search
        samples = torch.zeros_like(uniform_samples)
        
        for i in range(n_q - 1):
            mask = (uniform_samples >= self.quantiles[i]) & (uniform_samples < self.quantiles[i + 1])
            # Linear interpolation within bucket
            t = (uniform_samples - self.quantiles[i]) / (self.quantiles[i + 1] - self.quantiles[i] + 1e-8)
            interpolated = adjusted_quantiles[..., i] * (1 - t) + adjusted_quantiles[..., i + 1] * t
            samples = torch.where(mask, interpolated, samples)
        
        return samples


def quantile_loss(
    predictions: torch.Tensor,
    targets: torch.Tensor,
    quantiles: List[float],
    mask: torch.Tensor = None,
) -> torch.Tensor:
    """
    Compute quantile (pinball) loss.
    
    This loss trains the QuantileHead to predict proper quantiles.
    
    Args:
        predictions: [batch, n_stocks, horizon, n_features, n_quantiles]
        targets: [batch, n_stocks, horizon, n_features]
        quantiles: List of quantile levels
        mask: [batch, n_stocks] stock mask (True = ignore)
        
    Returns:
        Scalar loss
    """
    # Expand targets to match quantiles dimension
    targets = targets.unsqueeze(-1)  # [batch, n_stocks, horizon, n_features, 1]
    
    errors = targets - predictions
    
    quantile_tensor = torch.tensor(
        quantiles, device=predictions.device
    ).view(1, 1, 1, 1, -1)
    
    # Pinball loss: q * max(error, 0) + (1-q) * max(-error, 0)
    loss = torch.max(quantile_tensor * errors, (quantile_tensor - 1) * errors)
    
    # Apply mask if provided
    if mask is not None:
        # Expand mask to match loss shape
        mask_expanded = mask.unsqueeze(-1).unsqueeze(-1).unsqueeze(-1)
        loss = loss.masked_fill(mask_expanded, 0.0)
        n_valid = (~mask).sum() * loss.shape[2] * loss.shape[3] * loss.shape[4]
        loss = loss.sum() / (n_valid + 1e-8)
    else:
        loss = loss.mean()
    
    return loss
