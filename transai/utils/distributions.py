"""
Distribution utilities for TransAI.

Functions for manipulating probabilistic predictions
and sampling scenarios for GRPO.
"""

import torch
from typing import Tuple


def inflate_uncertainty(
    mu: torch.Tensor,
    sigma: torch.Tensor,
    fear_factor: float = 1.5,
) -> Tuple[torch.Tensor, torch.Tensor]:
    """
    Inflate uncertainty (sigma) by a fear factor.
    
    This is the "Factor Miedo" mechanism.
    Higher fear_factor = more conservative agent.
    
    The agent's World Model predicts σ based on data,
    but we artificially inflate it to make the agent
    more risk-averse during GRPO sampling.
    
    Args:
        mu: Mean predictions
        sigma: Std predictions
        fear_factor: Multiplier for sigma (>1 = more conservative)
        
    Returns:
        (mu, inflated_sigma)
    """
    inflated_sigma = sigma * fear_factor
    return mu, inflated_sigma


def sample_scenarios(
    mu: torch.Tensor,
    sigma: torch.Tensor,
    n_samples: int = 64,
    fear_factor: float = 1.0,
) -> torch.Tensor:
    """
    Sample multiple scenarios from the predicted distribution.
    
    Used by GRPO to imagine N parallel futures.
    
    Args:
        mu: Mean predictions [batch, n_stocks, horizon, features]
        sigma: Std predictions [batch, n_stocks, horizon, features]
        n_samples: Number of scenarios to sample
        fear_factor: Uncertainty inflation factor
        
    Returns:
        samples: [n_samples, batch, n_stocks, horizon, features]
    """
    # Inflate uncertainty
    adjusted_sigma = sigma * fear_factor
    
    # Create distribution
    dist = torch.distributions.Normal(mu, adjusted_sigma)
    
    # Sample using reparameterization trick (allows gradients)
    samples = dist.rsample((n_samples,))
    
    return samples


def compute_entropy(
    mu: torch.Tensor,
    sigma: torch.Tensor,
) -> torch.Tensor:
    """
    Compute entropy of the predicted distribution.
    
    High entropy = high uncertainty = agent should prefer cash.
    
    Args:
        mu: Mean predictions
        sigma: Std predictions
        
    Returns:
        entropy: Same shape as mu/sigma
    """
    dist = torch.distributions.Normal(mu, sigma)
    return dist.entropy()


def kl_divergence_normal(
    mu1: torch.Tensor,
    sigma1: torch.Tensor,
    mu2: torch.Tensor,
    sigma2: torch.Tensor,
) -> torch.Tensor:
    """
    KL divergence between two Gaussian distributions.
    
    KL(P1 || P2) = log(σ2/σ1) + (σ1² + (μ1-μ2)²)/(2σ2²) - 1/2
    
    Used to measure how surprised the World Model was
    by the actual outcome.
    
    Args:
        mu1, sigma1: First distribution (predicted)
        mu2, sigma2: Second distribution (actual)
        
    Returns:
        KL divergence (same shape as inputs)
    """
    p1 = torch.distributions.Normal(mu1, sigma1)
    p2 = torch.distributions.Normal(mu2, sigma2)
    
    return torch.distributions.kl_divergence(p1, p2)


def wasserstein_distance_normal(
    mu1: torch.Tensor,
    sigma1: torch.Tensor,
    mu2: torch.Tensor,
    sigma2: torch.Tensor,
) -> torch.Tensor:
    """
    2-Wasserstein distance between two 1D Gaussians.
    
    W2² = (μ1 - μ2)² + (σ1 - σ2)²
    
    This is more robust than KL divergence when distributions
    don't overlap well.
    
    Args:
        mu1, sigma1: First distribution
        mu2, sigma2: Second distribution
        
    Returns:
        Wasserstein distance squared
    """
    return (mu1 - mu2) ** 2 + (sigma1 - sigma2) ** 2
