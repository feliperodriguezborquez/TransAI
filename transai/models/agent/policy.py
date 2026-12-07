"""
Portfolio Policy Network for TransAI.

This is the "Trader" that decides portfolio weights.

Key Features:
1. Cash Bias K: Constant added to Cash logit before Softmax ("Factor Miedo")
2. Mask before Softmax: Non-existent stocks get -inf, ensuring 0 weight
3. Continuous action space: Outputs Softmax weights [stocks..., cash]
4. Works with variable number of stocks via padding mask
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Optional, Tuple
from dataclasses import dataclass

from transai.config import AgentConfig


@dataclass
class PolicyOutput:
    """Output container for policy network."""
    
    # Portfolio weights [batch, n_stocks + 1] - includes cash
    weights: torch.Tensor
    
    # Raw logits before softmax [batch, n_stocks + 1]
    logits: torch.Tensor
    
    # Individual scores [batch, n_stocks]
    stock_scores: torch.Tensor
    
    # Cash score (before bias) [batch, 1]
    raw_cash_score: torch.Tensor


class PortfolioPolicy(nn.Module):
    """
    Portfolio weight allocation policy.
    
    Takes World Model embeddings (stock representations) and outputs
    portfolio weights via Softmax.
    
    The key innovation is the CASH BIAS mechanism:
    - Before Softmax, we add a constant K to the Cash logit
    - This biases the agent toward holding cash unless there's strong signal
    - K=0: Normal behavior
    - K=2: Strong cash preference (conservative)
    - K=5: Very strong cash preference (paranoid)
    
    The Cash Bias acts as a learnable "fear threshold".
    """
    
    def __init__(
        self,
        d_model: int,
        config: AgentConfig,
    ):
        """
        Args:
            d_model: Dimension of stock representations from World Model
            config: Agent configuration with cash_bias_k and other params
        """
        super().__init__()
        
        self.d_model = d_model
        self.config = config
        
        # Stock scoring network
        self.stock_scorer = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Dropout(0.1),
            nn.Linear(d_model // 2, 1),
        )
        
        # Cash scoring (separate network, or could be a learnable embedding)
        # We use a simple linear from aggregated market state
        self.cash_scorer = nn.Sequential(
            nn.Linear(d_model, d_model // 2),
            nn.GELU(),
            nn.Linear(d_model // 2, 1),
        )
        
        # Cash bias - the "Factor Miedo"
        # Can be fixed or learnable
        self.register_buffer('cash_bias_k', torch.tensor(config.cash_bias_k))
        
        # Temperature (for exploration, NOT for fear)
        self.temperature = config.temperature
    
    def forward(
        self,
        stock_repr: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        entropy: Optional[torch.Tensor] = None,
    ) -> PolicyOutput:
        """
        Compute portfolio weights.
        
        Args:
            stock_repr: Stock representations [batch, n_stocks, d_model]
            stock_mask: [batch, n_stocks] True = stock doesn't exist (masked)
            entropy: Optional [batch, n_stocks] uncertainty from World Model
            
        Returns:
            PolicyOutput with weights, logits, and scores
        """
        batch, n_stocks, d_model = stock_repr.shape
        
        # Score each stock
        stock_scores = self.stock_scorer(stock_repr).squeeze(-1)  # [batch, n_stocks]
        
        # Global market state for cash scoring (mean pool)
        if stock_mask is not None:
            # Only pool non-masked stocks
            mask_expanded = stock_mask.unsqueeze(-1).float()
            market_state = (stock_repr * (1 - mask_expanded)).sum(dim=1)
            n_valid = (1 - mask_expanded.squeeze(-1)).sum(dim=1, keepdim=True).clamp(min=1)
            market_state = market_state / n_valid
        else:
            market_state = stock_repr.mean(dim=1)  # [batch, d_model]
        
        # Score cash position
        raw_cash_score = self.cash_scorer(market_state)  # [batch, 1]
        
        # Apply Cash Bias ("Factor Miedo")
        # Higher K = agent prefers cash unless strong buy signal
        cash_score_with_bias = raw_cash_score + self.cash_bias_k  # [batch, 1]
        
        # Optional: Increase cash bias when uncertainty is high
        if entropy is not None:
            # Mean entropy across stocks as uncertainty measure
            mean_entropy = entropy.mean(dim=(1, 2, 3), keepdim=False)  # [batch]
            # Add extra cash bias proportional to uncertainty
            cash_score_with_bias = cash_score_with_bias + mean_entropy.unsqueeze(-1) * 0.5
        
        # Combine into logits: [stocks..., cash]
        logits = torch.cat([stock_scores, cash_score_with_bias], dim=-1)  # [batch, n_stocks + 1]
        
        # Apply mask BEFORE softmax
        # Masked stocks get -inf, so they get ~0 weight after softmax
        if stock_mask is not None:
            # Add False for cash (cash is never masked)
            cash_mask = torch.zeros(batch, 1, dtype=torch.bool, device=stock_mask.device)
            full_mask = torch.cat([stock_mask, cash_mask], dim=-1)
            logits = logits.masked_fill(full_mask, float('-inf'))
        
        # Temperature-scaled softmax
        weights = F.softmax(logits / self.temperature, dim=-1)
        
        # Handle potential NaN from all-masked case
        weights = torch.nan_to_num(weights, nan=0.0)
        
        # Ensure weights sum to 1 (fix for edge cases)
        weights = weights / (weights.sum(dim=-1, keepdim=True) + 1e-8)
        
        return PolicyOutput(
            weights=weights,
            logits=logits,
            stock_scores=stock_scores,
            raw_cash_score=raw_cash_score,
        )
    
    def get_action(
        self,
        stock_repr: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        deterministic: bool = True,
    ) -> torch.Tensor:
        """
        Get action (portfolio weights) for execution.
        
        Args:
            stock_repr: Stock representations
            stock_mask: Stock mask
            deterministic: If True, return softmax weights directly.
                          If False, sample from Dirichlet.
                          
        Returns:
            weights: [batch, n_stocks + 1]
        """
        output = self.forward(stock_repr, stock_mask)
        
        if deterministic:
            return output.weights
        else:
            # Sample from Dirichlet for exploration
            # Use weights as concentration parameters
            concentration = output.weights * 10 + 1e-6  # Scale for reasonable variance
            dist = torch.distributions.Dirichlet(concentration)
            return dist.sample()
    
    def log_prob(
        self,
        stock_repr: torch.Tensor,
        actions: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Compute log probability of actions (for policy gradient).
        
        Args:
            stock_repr: Stock representations
            actions: Taken actions (portfolio weights)
            stock_mask: Stock mask
            
        Returns:
            log_prob: [batch]
        """
        output = self.forward(stock_repr, stock_mask)
        
        # Treat policy as Dirichlet distribution
        concentration = output.weights * 10 + 1e-6
        dist = torch.distributions.Dirichlet(concentration)
        
        return dist.log_prob(actions.clamp(min=1e-6, max=1-1e-6))
    
    def set_cash_bias(self, k: float):
        """
        Update cash bias dynamically.
        
        Useful for:
        - Increasing fear during high VIX periods
        - Gradual annealing during training
        """
        self.cash_bias_k.fill_(k)


class EntropyAwarePolicy(PortfolioPolicy):
    """
    Policy that automatically increases cash bias when uncertainty is high.
    
    Uses World Model's entropy (uncertainty) to modulate risk preference.
    High entropy → More cash
    Low entropy → Normal trading
    """
    
    def __init__(
        self,
        d_model: int,
        config: AgentConfig,
        entropy_sensitivity: float = 0.5,
    ):
        super().__init__(d_model, config)
        
        self.entropy_sensitivity = entropy_sensitivity
    
    def forward(
        self,
        stock_repr: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        entropy: Optional[torch.Tensor] = None,
    ) -> PolicyOutput:
        """
        Forward with entropy-aware cash bias.
        """
        batch, n_stocks, d_model = stock_repr.shape
        
        # Score stocks
        stock_scores = self.stock_scorer(stock_repr).squeeze(-1)
        
        # Global state
        if stock_mask is not None:
            mask_expanded = stock_mask.unsqueeze(-1).float()
            market_state = (stock_repr * (1 - mask_expanded)).sum(dim=1)
            n_valid = (1 - mask_expanded.squeeze(-1)).sum(dim=1, keepdim=True).clamp(min=1)
            market_state = market_state / n_valid
        else:
            market_state = stock_repr.mean(dim=1)
        
        # Cash score
        raw_cash_score = self.cash_scorer(market_state)
        
        # Dynamic cash bias based on entropy
        if entropy is not None:
            # Normalize entropy to [0, 1] range approximately
            mean_entropy = entropy.mean(dim=(1, 2, 3))  # [batch]
            dynamic_boost = mean_entropy * self.entropy_sensitivity
            cash_score_with_bias = raw_cash_score + self.cash_bias_k + dynamic_boost.unsqueeze(-1)
        else:
            cash_score_with_bias = raw_cash_score + self.cash_bias_k
        
        # Combine and mask
        logits = torch.cat([stock_scores, cash_score_with_bias], dim=-1)
        
        if stock_mask is not None:
            cash_mask = torch.zeros(batch, 1, dtype=torch.bool, device=stock_mask.device)
            full_mask = torch.cat([stock_mask, cash_mask], dim=-1)
            logits = logits.masked_fill(full_mask, float('-inf'))
        
        weights = F.softmax(logits / self.temperature, dim=-1)
        weights = torch.nan_to_num(weights, nan=0.0)
        weights = weights / (weights.sum(dim=-1, keepdim=True) + 1e-8)
        
        return PolicyOutput(
            weights=weights,
            logits=logits,
            stock_scores=stock_scores,
            raw_cash_score=raw_cash_score,
        )
