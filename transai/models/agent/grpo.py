"""
Group Relative Policy Optimization (GRPO) Agent for TransAI.

GRPO is the training algorithm that:
1. Samples N scenarios from the World Model
2. Evaluates each scenario with the current policy
3. Computes group-relative advantage (relative to the group's performance)
4. Updates policy to favor actions that performed well RELATIVE to alternatives

This is adapted from DeepSeek-R1's GRPO for reasoning,
applied here to financial decision-making.

Key Adaptation for Finance:
- Ground truth only for reward (not during planning)
- Fear factor inflates uncertainty for conservative sampling
- Risk-adjusted utility instead of raw returns
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass

from transai.config import AgentConfig, WorldModelConfig
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.agent.policy import PortfolioPolicy, PolicyOutput


@dataclass
class GRPOOutput:
    """Output from GRPO evaluation."""
    
    # Selected action (portfolio weights)
    action: torch.Tensor
    
    # Expected return across scenarios
    expected_return: torch.Tensor
    
    # Risk (variance) across scenarios
    risk: torch.Tensor
    
    # Utility = expected_return - lambda * risk
    utility: torch.Tensor
    
    # Individual scenario returns
    scenario_returns: torch.Tensor


class GRPOAgent(nn.Module):
    """
    GRPO-based portfolio allocation agent.
    
    Combines:
    - World Model: Imagines future scenarios
    - Policy: Decides portfolio weights
    - GRPO: Optimizes policy relative to group performance
    
    The key insight: We don't need perfect predictions.
    We sample MANY scenarios and optimize for robustness across them.
    """
    
    def __init__(
        self,
        world_model: ProbabilisticWorldModel,
        policy: PortfolioPolicy,
        config: AgentConfig,
    ):
        super().__init__()
        
        self.world_model = world_model
        self.policy = policy
        self.config = config
        
        # CRRA utility parameters
        self.risk_aversion_gamma = config.risk_aversion_gamma
    
    def crra_utility(self, returns: torch.Tensor) -> torch.Tensor:
        """
        Constant Relative Risk Aversion (CRRA) utility.
        
        U(x) = x^(1-γ) / (1-γ)  if γ != 1
        U(x) = log(x)           if γ = 1
        
        This utility function:
        - Penalizes losses more than it rewards gains
        - The higher γ, the more risk-averse
        
        Args:
            returns: Portfolio returns (1 + r, where r is percentage return)
            
        Returns:
            Utility values
        """
        gamma = self.risk_aversion_gamma
        
        # Ensure returns are positive (we add 1 to percentage returns)
        returns = returns.clamp(min=1e-6)
        
        if abs(gamma - 1.0) < 1e-6:
            return torch.log(returns)
        else:
            return (returns ** (1 - gamma) - 1) / (1 - gamma)
    
    def compute_scenario_returns(
        self,
        scenarios: torch.Tensor,
        weights: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Compute portfolio returns for each scenario.
        
        Args:
            scenarios: [n_scenarios, batch, n_stocks, horizon, 1] - predicted returns
            weights: [batch, n_stocks + 1] - portfolio weights (includes cash)
            stock_mask: [batch, n_stocks] - stock mask
            
        Returns:
            returns: [n_scenarios, batch, horizon] - portfolio returns per horizon
        """
        n_scenarios, batch, n_stocks, horizon, _ = scenarios.shape
        
        # Extract stock weights (exclude cash)
        stock_weights = weights[:, :-1]  # [batch, n_stocks]
        cash_weight = weights[:, -1:]    # [batch, 1]
        
        # Apply mask to weights (masked stocks should have 0 weight anyway)
        if stock_mask is not None:
            stock_weights = stock_weights.masked_fill(stock_mask, 0.0)
        
        # Expand weights for scenarios
        stock_weights = stock_weights.unsqueeze(0).unsqueeze(-1).unsqueeze(-1)
        # [1, batch, n_stocks, 1, 1]
        
        # Weighted sum of stock returns
        # scenarios: [n_scenarios, batch, n_stocks, horizon, 1]
        # stock_weights: [1, batch, n_stocks, 1, 1]
        weighted_returns = scenarios * stock_weights
        portfolio_stock_return = weighted_returns.sum(dim=2).squeeze(-1)
        # [n_scenarios, batch, horizon]
        
        # Cash return is 0 (or could add risk-free rate)
        # Final return is stock return weighted appropriately
        # (cash already factored into weights summing to 1)
        
        return portfolio_stock_return
    
    def evaluate_scenarios(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> GRPOOutput:
        """
        Sample scenarios and evaluate portfolio allocation.
        
        This is the core GRPO mechanism:
        1. Get predictions from World Model
        2. Sample N scenarios with inflated uncertainty (fear_factor)
        3. Get portfolio weights from Policy
        4. Compute returns for each scenario
        5. Aggregate into expected return and risk
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            stock_mask: [batch, n_stocks] True = stock doesn't exist
            
        Returns:
            GRPOOutput with action, expected return, risk, utility
        """
        batch = x.shape[0]
        
        # Step 1: Get World Model predictions
        mu, sigma = self.world_model(x, stock_mask)
        
        # Step 2: Sample scenarios with fear factor
        scenarios = self.world_model.sample_scenarios(
            x,
            n_scenarios=self.config.n_scenarios,
            fear_factor=self.config.fear_factor,
            stock_mask=stock_mask,
        )
        # [n_scenarios, batch, n_stocks, horizon, 1]
        
        # Step 3: Get stock representations for Policy
        # We need to re-run the encoder to get representations
        # In practice, cache this during training
        with torch.no_grad():
            # Get last layer representations
            # This is a simplified version; proper implementation caches encoder output
            stock_repr = self._get_stock_repr(x, stock_mask)
        
        # Get entropy for entropy-aware policy
        entropy = self.world_model.compute_entropy(x, stock_mask)
        
        # Step 4: Get portfolio weights from Policy
        policy_output = self.policy(stock_repr, stock_mask, entropy)
        weights = policy_output.weights  # [batch, n_stocks + 1]
        
        # Step 5: Compute returns for each scenario
        scenario_returns = self.compute_scenario_returns(
            scenarios, weights, stock_mask
        )
        # [n_scenarios, batch, horizon]
        
        # Aggregate across horizon (cumulative return)
        cumulative_returns = (1 + scenario_returns).prod(dim=-1)  # [n_scenarios, batch]
        
        # Step 6: Compute risk-adjusted metrics
        expected_return = cumulative_returns.mean(dim=0)  # [batch]
        risk = cumulative_returns.var(dim=0)  # [batch]
        
        # Utility = E[return] - λ * Var[return]
        utility = expected_return - self.config.risk_aversion_gamma * risk
        
        return GRPOOutput(
            action=weights,
            expected_return=expected_return,
            risk=risk,
            utility=utility,
            scenario_returns=scenario_returns,
        )
    
    def _get_stock_repr(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Extract stock representations from World Model encoder.
        
        This is a helper to get intermediate representations for the Policy.
        In practice, this would be cached during forward pass.
        """
        batch, n_stocks, seq_len, n_features = x.shape
        
        # Reshape for processing
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        
        # Apply RevIN
        if self.world_model.revin is not None:
            x_flat, _ = self.world_model.revin(x_flat, mode='norm')
        
        # Patch embedding
        x_patches = self.world_model.patch_embed(x_flat)
        
        # Positional encoding
        x_patches = x_patches.transpose(0, 1)
        x_patches = self.world_model.pos_encoding(x_patches)
        x_patches = x_patches.transpose(0, 1)
        
        # Temporal encoder
        for encoder_layer in self.world_model.temporal_encoder:
            x_patches = encoder_layer(x_patches)
        
        # Pool
        x_pooled = x_patches.view(batch * n_stocks, -1)
        x_pooled = self.world_model.temporal_pool(x_pooled)
        
        # Reshape
        stock_repr = x_pooled.view(batch, n_stocks, -1)
        
        # Cross-stock attention
        stock_repr = self.world_model.cross_stock_attn(stock_repr, stock_mask)
        
        return stock_repr
    
    def compute_grpo_loss(
        self,
        x: torch.Tensor,
        ground_truth_returns: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        """
        Compute GRPO loss for training.
        
        Key insight: We use GROUND TRUTH only for the reward,
        never during the planning/decision phase.
        
        The agent decided based on its imagination (World Model),
        then we judge it based on reality (ground truth).
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            ground_truth_returns: Actual returns [batch, n_stocks, horizon, 1]
            stock_mask: Stock mask
            
        Returns:
            Dictionary with loss components
        """
        # Get agent's decision based on its imagination
        grpo_output = self.evaluate_scenarios(x, stock_mask)
        weights = grpo_output.action
        
        # Compute ACTUAL return using ground truth
        actual_portfolio_return = self._compute_actual_return(
            weights, ground_truth_returns, stock_mask
        )
        
        # GRPO: Compare against group baseline
        # In standard GRPO, we'd have multiple policy samples
        # Here we simplify to comparing against expected return from scenarios
        baseline_return = grpo_output.expected_return
        
        # Advantage: How much better was reality vs expectation?
        advantage = actual_portfolio_return - baseline_return.detach()
        
        # Policy gradient loss
        log_prob = self.policy.log_prob(
            self._get_stock_repr(x, stock_mask),
            weights,
            stock_mask,
        )
        
        policy_loss = -(log_prob * advantage).mean()
        
        # World Model calibration loss
        # Penalize if predictions were very different from reality
        mu, sigma = self.world_model(x, stock_mask)
        gt_dist = torch.distributions.Normal(
            ground_truth_returns, 
            sigma.detach()  # Use predicted sigma as reference
        )
        pred_dist = torch.distributions.Normal(mu, sigma)
        
        kl_loss = torch.distributions.kl_divergence(pred_dist, gt_dist)
        if stock_mask is not None:
            kl_loss = kl_loss.masked_fill(stock_mask.unsqueeze(-1).unsqueeze(-1), 0.0)
        kl_loss = kl_loss.mean()
        
        return {
            'total_loss': policy_loss + 0.1 * kl_loss,
            'policy_loss': policy_loss,
            'kl_loss': kl_loss,
            'advantage_mean': advantage.mean(),
            'actual_return': actual_portfolio_return.mean(),
            'expected_return': baseline_return.mean(),
        }
    
    def _compute_actual_return(
        self,
        weights: torch.Tensor,
        ground_truth_returns: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """
        Compute actual portfolio return using ground truth.
        
        This is the ONLY place where we use future information,
        and it's only for computing the reward, not for decision-making.
        """
        batch, n_stocks, horizon, _ = ground_truth_returns.shape
        
        # Extract stock weights
        stock_weights = weights[:, :-1]
        
        if stock_mask is not None:
            stock_weights = stock_weights.masked_fill(stock_mask, 0.0)
        
        # Weighted returns
        # ground_truth_returns: [batch, n_stocks, horizon, 1]
        # stock_weights: [batch, n_stocks]
        weighted = ground_truth_returns.squeeze(-1) * stock_weights.unsqueeze(-1)
        portfolio_returns = weighted.sum(dim=1)  # [batch, horizon]
        
        # Cumulative return
        cumulative = (1 + portfolio_returns).prod(dim=-1)  # [batch]
        
        return cumulative
    
    def act(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        deterministic: bool = True,
    ) -> torch.Tensor:
        """
        Get action for deployment.
        
        Args:
            x: Market data
            stock_mask: Stock mask
            deterministic: Whether to sample or use mode
            
        Returns:
            Portfolio weights [batch, n_stocks + 1]
        """
        with torch.no_grad():
            grpo_output = self.evaluate_scenarios(x, stock_mask)
            
            if deterministic:
                return grpo_output.action
            else:
                # Add some exploration noise
                noise = torch.randn_like(grpo_output.action) * 0.01
                weights = grpo_output.action + noise
                weights = F.softmax(weights, dim=-1)
                return weights
