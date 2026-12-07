"""
Group reward-Decoupled Normalization Policy Optimization (GDPO) for TransAI.

GDPO (January 2026) improves upon GRPO by addressing "reward collapse":
- GRPO: Sums rewards THEN normalizes → loses individual reward signals
- GDPO: Normalizes EACH reward THEN combines → preserves distinct gradients

Key benefits for portfolio optimization:
1. Multi-objective optimization without signal interference
2. Better handling of conflicting goals (return vs drawdown)
3. +15% convergence improvement over GRPO (per paper benchmarks)

Reference: "GDPO: Group reward-Decoupled Normalization Policy Optimization 
            for Multi-reward RL Optimization" (arXiv, January 2026)
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
from typing import Dict, List, Optional, Tuple
from dataclasses import dataclass, field

from transai.config import AgentConfig, WorldModelConfig
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.agent.policy import PortfolioPolicy, PolicyOutput


@dataclass
class GDPOConfig:
    """Configuration for GDPO agent with multi-objective rewards."""
    
    # Base agent config
    n_scenarios: int = 64
    temperature: float = 1.0
    cash_bias_k: float = 2.0
    fear_factor: float = 1.5
    
    # GDPO-specific: reward weights for each objective
    reward_weights: Dict[str, float] = field(default_factory=lambda: {
        'return': 1.0,
        'sharpe': 0.5,
        'drawdown': 0.3,
        'turnover': 0.1,
    })
    
    # Normalization parameters
    eps: float = 1e-8
    clip_advantage: float = 5.0  # Clip extreme advantages
    
    # Risk control
    risk_aversion_gamma: float = 2.0
    max_position_weight: float = 0.25
    min_cash_weight: float = 0.0


@dataclass
class GDPOOutput:
    """Output from GDPO evaluation with per-reward breakdowns."""
    
    # Selected action (portfolio weights)
    action: torch.Tensor
    
    # Individual reward components [batch]
    rewards: Dict[str, torch.Tensor]
    
    # Per-reward normalized advantages [batch]
    advantages: Dict[str, torch.Tensor]
    
    # Combined advantage [batch]
    combined_advantage: torch.Tensor
    
    # Utility metrics
    expected_return: torch.Tensor
    risk: torch.Tensor
    max_drawdown: torch.Tensor


class RewardNormalizer:
    """
    Running statistics for per-reward normalization.
    
    Each reward is normalized using its own running mean/std,
    preserving the relative importance of each signal.
    """
    
    def __init__(self, reward_names: List[str], momentum: float = 0.99):
        self.reward_names = reward_names
        self.momentum = momentum
        
        # Running statistics per reward
        self.running_mean = {name: 0.0 for name in reward_names}
        self.running_var = {name: 1.0 for name in reward_names}
        self.count = {name: 0 for name in reward_names}
    
    def normalize(
        self, 
        rewards: Dict[str, torch.Tensor],
        update_stats: bool = True,
    ) -> Dict[str, torch.Tensor]:
        """
        Normalize each reward independently using running statistics.
        
        This is the KEY difference from GRPO:
        - GRPO: normalize(sum(rewards))
        - GDPO: {name: normalize(reward) for name, reward in rewards}
        """
        normalized = {}
        
        for name, reward in rewards.items():
            if name not in self.running_mean:
                self.running_mean[name] = 0.0
                self.running_var[name] = 1.0
                self.count[name] = 0
            
            # Update running statistics
            if update_stats:
                batch_mean = reward.mean().item()
                batch_var = reward.var().item() + 1e-8
                
                if self.count[name] == 0:
                    self.running_mean[name] = batch_mean
                    self.running_var[name] = batch_var
                else:
                    self.running_mean[name] = (
                        self.momentum * self.running_mean[name] + 
                        (1 - self.momentum) * batch_mean
                    )
                    self.running_var[name] = (
                        self.momentum * self.running_var[name] + 
                        (1 - self.momentum) * batch_var
                    )
                self.count[name] += 1
            
            # Normalize
            normalized[name] = (
                (reward - self.running_mean[name]) / 
                (self.running_var[name] ** 0.5 + 1e-8)
            )
        
        return normalized


class GDPOAgent(nn.Module):
    """
    GDPO-based portfolio allocation agent.
    
    Key differences from GRPOAgent:
    1. Multi-objective rewards (return, sharpe, drawdown, turnover)
    2. Per-reward normalization (prevents reward collapse)
    3. Weighted combination of normalized advantages
    
    The GDPO approach ensures each reward signal contributes
    meaningfully to policy updates, even when rewards have
    different scales or distributions.
    """
    
    def __init__(
        self,
        world_model: ProbabilisticWorldModel,
        policy: PortfolioPolicy,
        config: GDPOConfig,
    ):
        super().__init__()
        
        self.world_model = world_model
        self.policy = policy
        self.config = config
        
        # Per-reward normalizer
        self.reward_normalizer = RewardNormalizer(
            list(config.reward_weights.keys())
        )
        
        # CRRA utility for return calculation
        self.risk_aversion_gamma = config.risk_aversion_gamma
    
    def compute_multi_objective_rewards(
        self,
        scenario_returns: torch.Tensor,
        weights: torch.Tensor,
        prev_weights: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        """
        Compute multiple reward objectives.
        
        Args:
            scenario_returns: [n_scenarios, batch, horizon]
            weights: [batch, n_stocks + 1]
            prev_weights: [batch, n_stocks + 1] for turnover calculation
            
        Returns:
            Dictionary of reward tensors, each [batch]
        """
        n_scenarios, batch, horizon = scenario_returns.shape
        
        rewards = {}
        
        # 1. Raw Return: Mean cumulative return across scenarios
        cumulative = (1 + scenario_returns).prod(dim=-1)  # [n_scenarios, batch]
        rewards['return'] = cumulative.mean(dim=0)  # [batch]
        
        # 2. Sharpe Ratio: Return / Volatility
        mean_return = scenario_returns.mean(dim=(0, 2))  # [batch]
        std_return = scenario_returns.std(dim=(0, 2)) + 1e-8  # [batch]
        rewards['sharpe'] = mean_return / std_return
        
        # 3. Maximum Drawdown (negative, lower is better)
        # Compute per-scenario drawdowns
        cumulative_full = (1 + scenario_returns).cumprod(dim=-1)  # [n_scenarios, batch, horizon]
        running_max = cumulative_full.cummax(dim=-1).values
        drawdowns = (running_max - cumulative_full) / (running_max + 1e-8)
        max_dd = drawdowns.max(dim=-1).values.mean(dim=0)  # [batch]
        rewards['drawdown'] = -max_dd  # Negative because we want to minimize
        
        # 4. Turnover Cost (negative, lower is better)
        if prev_weights is not None:
            turnover = (weights - prev_weights).abs().sum(dim=-1)  # [batch]
            rewards['turnover'] = -turnover
        else:
            rewards['turnover'] = torch.zeros(batch, device=weights.device)
        
        return rewards
    
    def evaluate_scenarios(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        prev_weights: Optional[torch.Tensor] = None,
    ) -> GDPOOutput:
        """
        Sample scenarios and evaluate with multi-objective rewards.
        
        GDPO flow:
        1. World Model predicts μ, σ
        2. Sample N scenarios with fear_factor
        3. Policy generates weights
        4. Compute multiple reward objectives
        5. (Training) Normalize each reward separately
        """
        batch = x.shape[0]
        
        # Step 1-2: Get scenarios from World Model
        mu, sigma = self.world_model(x, stock_mask)
        scenarios = self.world_model.sample_scenarios(
            x,
            n_scenarios=self.config.n_scenarios,
            fear_factor=self.config.fear_factor,
            stock_mask=stock_mask,
        )
        # [n_scenarios, batch, n_stocks, horizon, 1]
        
        # Step 3: Get policy action
        stock_repr = self._get_stock_repr(x, stock_mask)
        entropy = self.world_model.compute_entropy(x, stock_mask)
        policy_output = self.policy(stock_repr, stock_mask, entropy)
        weights = policy_output.weights
        
        # Step 4: Compute scenario portfolio returns
        scenario_returns = self._compute_scenario_returns(
            scenarios, weights, stock_mask
        )
        # [n_scenarios, batch, horizon]
        
        # Step 5: Compute multi-objective rewards
        rewards = self.compute_multi_objective_rewards(
            scenario_returns, weights, prev_weights
        )
        
        # GDPO key step: Normalize each reward separately
        advantages = self.reward_normalizer.normalize(rewards, update_stats=self.training)
        
        # Clip extreme advantages for stability
        advantages = {
            k: v.clamp(-self.config.clip_advantage, self.config.clip_advantage)
            for k, v in advantages.items()
        }
        
        # Weighted combination
        combined_advantage = sum(
            self.config.reward_weights.get(k, 0) * v 
            for k, v in advantages.items()
        )
        
        return GDPOOutput(
            action=weights,
            rewards=rewards,
            advantages=advantages,
            combined_advantage=combined_advantage,
            expected_return=rewards['return'],
            risk=scenario_returns.var(dim=0).mean(dim=-1),
            max_drawdown=-rewards['drawdown'],
        )
    
    def _get_stock_repr(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """Extract stock representations from World Model encoder."""
        batch, n_stocks, seq_len, n_features = x.shape
        
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        
        if self.world_model.revin is not None:
            x_flat, _ = self.world_model.revin(x_flat, mode='norm')
        
        x_patches = self.world_model.patch_embed(x_flat)
        x_patches = x_patches.transpose(0, 1)
        x_patches = self.world_model.pos_encoding(x_patches)
        x_patches = x_patches.transpose(0, 1)
        
        for encoder_layer in self.world_model.temporal_encoder:
            x_patches = encoder_layer(x_patches)
        
        x_pooled = x_patches.view(batch * n_stocks, -1)
        x_pooled = self.world_model.temporal_pool(x_pooled)
        
        stock_repr = x_pooled.view(batch, n_stocks, -1)
        stock_repr = self.world_model.cross_stock_attn(stock_repr, stock_mask)
        
        return stock_repr
    
    def _compute_scenario_returns(
        self,
        scenarios: torch.Tensor,
        weights: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """Compute portfolio returns for each scenario."""
        n_scenarios, batch, n_stocks, horizon, _ = scenarios.shape
        
        stock_weights = weights[:, :-1]
        
        if stock_mask is not None:
            stock_weights = stock_weights.masked_fill(stock_mask, 0.0)
        
        stock_weights = stock_weights.unsqueeze(0).unsqueeze(-1).unsqueeze(-1)
        weighted_returns = scenarios * stock_weights
        portfolio_returns = weighted_returns.sum(dim=2).squeeze(-1)
        
        return portfolio_returns
    
    def compute_gdpo_loss(
        self,
        x: torch.Tensor,
        ground_truth_returns: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        prev_weights: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        """
        Compute GDPO loss with decoupled reward normalization.
        
        Key difference from GRPO:
        - GRPO: policy_loss = -log_prob * normalize(total_advantage)
        - GDPO: policy_loss = -log_prob * sum(w_i * normalize(advantage_i))
        """
        # Get agent's decision based on imagination
        gdpo_output = self.evaluate_scenarios(x, stock_mask, prev_weights)
        weights = gdpo_output.action
        
        # Compute ACTUAL rewards using ground truth
        actual_rewards = self._compute_actual_rewards(
            weights, ground_truth_returns, stock_mask, prev_weights
        )
        
        # GDPO: Normalize each actual reward separately
        actual_advantages = self.reward_normalizer.normalize(
            actual_rewards, update_stats=True
        )
        
        # Weighted combination of advantages
        combined_actual_advantage = sum(
            self.config.reward_weights.get(k, 0) * v 
            for k, v in actual_advantages.items()
        )
        
        # Policy gradient loss
        stock_repr = self._get_stock_repr(x, stock_mask)
        log_prob = self.policy.log_prob(stock_repr, weights, stock_mask)
        
        policy_loss = -(log_prob * combined_actual_advantage.detach()).mean()
        
        # World Model calibration loss
        mu, sigma = self.world_model(x, stock_mask)
        gt_dist = torch.distributions.Normal(
            ground_truth_returns,
            sigma.detach()
        )
        pred_dist = torch.distributions.Normal(mu, sigma)
        kl_loss = torch.distributions.kl_divergence(pred_dist, gt_dist)
        
        if stock_mask is not None:
            kl_loss = kl_loss.masked_fill(
                stock_mask.unsqueeze(-1).unsqueeze(-1), 0.0
            )
        kl_loss = kl_loss.mean()
        
        return {
            'total_loss': policy_loss + 0.1 * kl_loss,
            'policy_loss': policy_loss,
            'kl_loss': kl_loss,
            'advantage_return': actual_advantages['return'].mean(),
            'advantage_sharpe': actual_advantages['sharpe'].mean(),
            'advantage_drawdown': actual_advantages['drawdown'].mean(),
            'actual_return': actual_rewards['return'].mean(),
            'actual_sharpe': actual_rewards['sharpe'].mean(),
            'max_drawdown': (-actual_rewards['drawdown']).mean(),
        }
    
    def _compute_actual_rewards(
        self,
        weights: torch.Tensor,
        ground_truth_returns: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        prev_weights: Optional[torch.Tensor] = None,
    ) -> Dict[str, torch.Tensor]:
        """Compute actual rewards using ground truth data."""
        batch, n_stocks, horizon, _ = ground_truth_returns.shape
        
        stock_weights = weights[:, :-1]
        if stock_mask is not None:
            stock_weights = stock_weights.masked_fill(stock_mask, 0.0)
        
        # Portfolio returns [batch, horizon]
        weighted_returns = ground_truth_returns.squeeze(-1) * stock_weights.unsqueeze(-1)
        portfolio_returns = weighted_returns.sum(dim=1)
        
        rewards = {}
        
        # 1. Cumulative return
        cumulative = (1 + portfolio_returns).prod(dim=-1)
        rewards['return'] = cumulative
        
        # 2. Sharpe
        mean_ret = portfolio_returns.mean(dim=-1)
        std_ret = portfolio_returns.std(dim=-1) + 1e-8
        rewards['sharpe'] = mean_ret / std_ret
        
        # 3. Max Drawdown
        cumulative_curve = (1 + portfolio_returns).cumprod(dim=-1)
        running_max = cumulative_curve.cummax(dim=-1).values
        drawdowns = (running_max - cumulative_curve) / (running_max + 1e-8)
        max_dd = drawdowns.max(dim=-1).values
        rewards['drawdown'] = -max_dd
        
        # 4. Turnover
        if prev_weights is not None:
            turnover = (weights - prev_weights).abs().sum(dim=-1)
            rewards['turnover'] = -turnover
        else:
            rewards['turnover'] = torch.zeros(batch, device=weights.device)
        
        return rewards
    
    def act(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
        prev_weights: Optional[torch.Tensor] = None,
        deterministic: bool = True,
    ) -> torch.Tensor:
        """Get action for deployment."""
        with torch.no_grad():
            gdpo_output = self.evaluate_scenarios(x, stock_mask, prev_weights)
            
            if deterministic:
                return gdpo_output.action
            else:
                noise = torch.randn_like(gdpo_output.action) * 0.01
                weights = gdpo_output.action + noise
                weights = F.softmax(weights, dim=-1)
                return weights
