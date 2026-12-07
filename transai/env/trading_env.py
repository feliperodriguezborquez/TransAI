"""
Trading Environment for TransAI.

A Gym-style environment that simulates portfolio trading with realistic friction:
- Transaction costs via Square Root Impact Model
- Spread penalty (pessimistic: buy at High, sell at Low)
- VIX-based panic multiplier
- Variable stock universe via masking

The environment ONLY provides rewards based on GROUND TRUTH.
The agent must make decisions using its imagination (World Model).
"""

import numpy as np
import torch
from typing import Dict, List, Optional, Tuple, Any
from dataclasses import dataclass, field
import logging

from transai.config import EnvConfig

logger = logging.getLogger(__name__)


@dataclass
class EnvState:
    """Current state of the trading environment."""
    
    # Market data [n_stocks, seq_len, n_features]
    ohlcv: np.ndarray
    
    # Stock mask [n_stocks] - True = stock doesn't exist
    mask: np.ndarray
    
    # Current portfolio weights [n_stocks + 1] (includes cash)
    portfolio: np.ndarray
    
    # Current capital value
    capital: float
    
    # Macro context [n_macro_features]
    macro: np.ndarray
    
    # Current date/step index
    step: int
    
    # Active ticker list
    active_tickers: List[str] = field(default_factory=list)


@dataclass
class StepResult:
    """Result of taking a step in the environment."""
    
    # New state
    state: EnvState
    
    # Scalar reward
    reward: float
    
    # Whether episode is done
    done: bool
    
    # Additional info
    info: Dict[str, Any]


def compute_impact_cost(
    order_value: float,
    daily_volume: float,
    volatility: float,
    vix: Optional[float] = None,
    panic_threshold: float = 40.0,
    panic_multiplier: float = 5.0,
) -> float:
    """
    Compute market impact cost using the Square Root Law.
    
    The Square Root Law is the industry standard for estimating
    how much your order will move the market against you.
    
    Formula:
        impact = σ * sqrt(order_value / avg_volume)
    
    Where:
        σ = daily volatility
        order_value = size of your order in dollars
        avg_volume = average daily trading volume in dollars
    
    When VIX is high (panic mode), costs are multiplied because:
    - Liquidity evaporates
    - Bid-ask spreads widen
    - Market makers step back
    
    Args:
        order_value: Size of order in dollars
        daily_volume: Average daily volume in dollars
        volatility: Daily volatility (std of returns)
        vix: Current VIX value (optional)
        panic_threshold: VIX level above which costs multiply
        panic_multiplier: Cost multiplier during panic
        
    Returns:
        Impact cost as a fraction (e.g., 0.001 = 0.1%)
    """
    if daily_volume <= 0:
        return 0.1  # 10% cost for illiquid stocks
    
    # Square root impact model
    participation_rate = order_value / daily_volume
    base_impact = volatility * np.sqrt(participation_rate)
    
    # Apply panic multiplier if VIX is high
    if vix is not None and vix > panic_threshold:
        base_impact *= panic_multiplier
    
    # Cap at reasonable maximum (10%)
    return min(base_impact, 0.1)


def compute_spread_penalty(
    action: float,
    high: float,
    low: float,
    close: float,
) -> float:
    """
    Compute spread penalty using pessimistic assumption.
    
    For the Chilean market (low liquidity), we assume:
    - If BUYING: You pay the HIGH price
    - If SELLING: You get the LOW price
    
    This is the worst-case within daily granularity.
    
    Args:
        action: Trade direction (positive = buy, negative = sell)
        high: Day's high price
        low: Day's low price
        close: Day's close price
        
    Returns:
        Spread penalty as a fraction
    """
    if close <= 0:
        return 0.0
    
    if action > 0:  # Buying
        execution_price = high
    else:  # Selling
        execution_price = low
    
    slippage = abs(execution_price - close) / close
    return slippage


class TransAIEnv:
    """
    Trading environment for TransAI GRPO training.
    
    This is a Gym-style environment that:
    1. Provides market state (OHLCV, macro, current portfolio)
    2. Accepts portfolio weight actions
    3. Computes rewards with realistic transaction costs
    4. Handles variable number of stocks via masking
    
    Key Design:
    - The environment provides GROUND TRUTH for reward calculation
    - The agent must use its World Model for planning
    - This separation is critical to avoid look-ahead bias
    """
    
    def __init__(
        self,
        ohlcv_data: np.ndarray,
        volume_data: np.ndarray,
        macro_data: np.ndarray,
        masks: np.ndarray,
        tickers: List[str],
        config: EnvConfig,
        returns_data: Optional[np.ndarray] = None,
    ):
        """
        Initialize the trading environment.
        
        Args:
            ohlcv_data: [n_dates, max_stocks, 5] OHLCV data
            volume_data: [n_dates, max_stocks] daily volume
            macro_data: [n_dates, n_macro] macro indicators (VIX, etc.)
            masks: [n_dates, max_stocks] stock availability masks
            tickers: List of all possible tickers
            config: Environment configuration
            returns_data: Optional precomputed returns [n_dates, max_stocks]
        """
        self.ohlcv_data = ohlcv_data
        self.volume_data = volume_data
        self.macro_data = macro_data
        self.masks = masks
        self.tickers = tickers
        self.config = config
        
        # Precompute returns if not provided
        if returns_data is not None:
            self.returns_data = returns_data
        else:
            # Compute returns from close prices (index 3)
            close_prices = ohlcv_data[:, :, 3]
            self.returns_data = np.zeros_like(close_prices)
            self.returns_data[1:] = (close_prices[1:] - close_prices[:-1]) / (close_prices[:-1] + 1e-8)
        
        self.n_dates = ohlcv_data.shape[0]
        self.max_stocks = ohlcv_data.shape[1]
        self.seq_len = config.max_stocks  # Will be set properly
        
        # State tracking
        self.current_step = 0
        self.portfolio = None
        self.capital = config.initial_capital
        
        # Extract VIX index if available
        self.vix_idx = 2  # Assuming VIX is 3rd macro indicator
    
    def reset(
        self,
        start_step: Optional[int] = None,
        initial_capital: Optional[float] = None,
    ) -> EnvState:
        """
        Reset the environment to initial state.
        
        Args:
            start_step: Starting step index (default: 0)
            initial_capital: Starting capital (default: from config)
            
        Returns:
            Initial state
        """
        self.current_step = start_step if start_step is not None else 60  # Need history
        self.capital = initial_capital if initial_capital is not None else self.config.initial_capital
        
        # Start with all cash
        self.portfolio = np.zeros(self.max_stocks + 1)
        self.portfolio[-1] = 1.0  # 100% cash
        
        return self._get_state()
    
    def _get_state(self) -> EnvState:
        """Get current environment state."""
        
        # Get OHLCV history (last seq_len days)
        start_idx = max(0, self.current_step - 60)
        ohlcv = self.ohlcv_data[start_idx:self.current_step]
        
        # Current mask
        mask = self.masks[self.current_step]
        
        # Current macro
        macro = self.macro_data[self.current_step]
        
        # Active tickers
        active_tickers = [
            self.tickers[i] for i in range(len(self.tickers))
            if i < len(mask) and not mask[i]
        ]
        
        return EnvState(
            ohlcv=ohlcv,
            mask=mask,
            portfolio=self.portfolio.copy(),
            capital=self.capital,
            macro=macro,
            step=self.current_step,
            active_tickers=active_tickers,
        )
    
    def step(self, action: np.ndarray) -> StepResult:
        """
        Execute one trading step.
        
        Args:
            action: Portfolio weights [max_stocks + 1] (includes cash)
                   Must sum to 1
                   
        Returns:
            StepResult with new state, reward, done, info
        """
        # Validate action
        action = self._validate_action(action)
        
        # Get current state data
        current_mask = self.masks[self.current_step]
        current_ohlcv = self.ohlcv_data[self.current_step]
        current_volume = self.volume_data[self.current_step]
        current_macro = self.macro_data[self.current_step]
        
        # Get VIX for panic mode
        vix = current_macro[self.vix_idx] if len(current_macro) > self.vix_idx else None
        
        # Compute rebalancing trades
        old_weights = self.portfolio.copy()
        new_weights = action.copy()
        trade_weights = new_weights - old_weights  # [max_stocks + 1]
        
        # Compute transaction costs
        total_cost = 0.0
        cost_breakdown = {}
        
        for i in range(self.max_stocks):
            if current_mask[i]:  # Stock doesn't exist
                continue
            
            trade_value = abs(trade_weights[i]) * self.capital
            if trade_value < 1.0:  # Skip tiny trades
                continue
            
            # Get stock data
            close = current_ohlcv[i, 3]
            high = current_ohlcv[i, 1]
            low = current_ohlcv[i, 2]
            volume_dollars = current_volume[i] * close
            volatility = self._get_volatility(i)
            
            # Impact cost
            impact = compute_impact_cost(
                order_value=trade_value,
                daily_volume=volume_dollars,
                volatility=volatility,
                vix=vix,
                panic_threshold=self.config.vix_panic_threshold,
                panic_multiplier=self.config.panic_cost_multiplier,
            )
            
            # Spread penalty (if enabled)
            if self.config.use_pessimistic_spread:
                spread = compute_spread_penalty(
                    action=trade_weights[i],
                    high=high,
                    low=low,
                    close=close,
                )
            else:
                spread = self.config.base_spread_bps / 10000.0
            
            # Total cost for this trade
            stock_cost = (impact + spread) * trade_value
            total_cost += stock_cost
            
            if self.tickers[i] not in cost_breakdown:
                cost_breakdown[self.tickers[i]] = {
                    'impact': impact,
                    'spread': spread,
                    'trade_value': trade_value,
                    'cost': stock_cost,
                }
        
        # Apply transaction costs
        self.capital -= total_cost
        
        # Move to next step
        self.current_step += 1
        
        # Check if done
        done = self.current_step >= self.n_dates - 1
        
        if not done:
            # Get next period returns (GROUND TRUTH)
            next_returns = self.returns_data[self.current_step]
            
            # Compute portfolio return
            stock_weights = new_weights[:-1]
            portfolio_return = np.sum(stock_weights * next_returns)
            
            # Update capital
            stock_capital = self.capital * (1 - new_weights[-1])  # Non-cash portion
            cash_capital = self.capital * new_weights[-1]
            
            self.capital = stock_capital * (1 + portfolio_return) + cash_capital
            
            # Compute reward (risk-adjusted)
            raw_return = portfolio_return
            
            # Penalty for high variance in recent performance
            # This encourages smoother returns
            variance_penalty = 0.0  # Would need history tracking
            
            reward = raw_return - self.config.reward_lambda * variance_penalty - (total_cost / self.capital)
        else:
            reward = 0.0
            portfolio_return = 0.0
        
        # Update portfolio weights
        self.portfolio = new_weights
        
        # Build info dict
        info = {
            'capital': self.capital,
            'portfolio_return': portfolio_return if not done else 0.0,
            'transaction_cost': total_cost,
            'cost_breakdown': cost_breakdown,
            'vix': vix,
            'step': self.current_step,
        }
        
        return StepResult(
            state=self._get_state() if not done else None,
            reward=reward,
            done=done,
            info=info,
        )
    
    def _validate_action(self, action: np.ndarray) -> np.ndarray:
        """Validate and normalize action."""
        
        # Ensure correct shape
        if len(action) != self.max_stocks + 1:
            raise ValueError(f"Action must have {self.max_stocks + 1} elements")
        
        # Ensure non-negative
        action = np.clip(action, 0, 1)
        
        # Zero out masked stocks
        action[:-1] = np.where(self.masks[self.current_step], 0, action[:-1])
        
        # Normalize to sum to 1
        action_sum = action.sum()
        if action_sum > 0:
            action = action / action_sum
        else:
            action[-1] = 1.0  # All cash if invalid
        
        return action
    
    def _get_volatility(self, stock_idx: int) -> float:
        """Get rolling volatility for a stock."""
        
        # Look back 20 days
        start_idx = max(0, self.current_step - 20)
        returns = self.returns_data[start_idx:self.current_step, stock_idx]
        
        if len(returns) < 5:
            return 0.02  # Default 2% daily vol
        
        return np.std(returns) + 1e-6
    
    def get_tensor_state(self, device: str = 'cpu') -> Tuple[torch.Tensor, torch.Tensor, torch.Tensor]:
        """
        Get state as PyTorch tensors.
        
        Returns:
            (ohlcv, mask, macro) tensors ready for model input
        """
        state = self._get_state()
        
        # OHLCV: [1, n_stocks, seq_len, 5]
        ohlcv = torch.from_numpy(state.ohlcv).float().permute(1, 0, 2).unsqueeze(0)
        
        # Mask: [1, n_stocks]
        mask = torch.from_numpy(state.mask).bool().unsqueeze(0)
        
        # Macro: [1, n_macro]
        macro = torch.from_numpy(state.macro).float().unsqueeze(0)
        
        return (
            ohlcv.to(device),
            mask.to(device),
            macro.to(device),
        )
    
    def render(self) -> str:
        """Render current state as string."""
        state = self._get_state()
        
        lines = [
            f"Step: {state.step}/{self.n_dates}",
            f"Capital: ${state.capital:,.2f}",
            f"Active stocks: {len(state.active_tickers)}",
            f"Cash weight: {state.portfolio[-1]:.1%}",
        ]
        
        # Top holdings
        stock_weights = state.portfolio[:-1]
        top_indices = np.argsort(stock_weights)[-5:][::-1]
        
        lines.append("Top holdings:")
        for idx in top_indices:
            if stock_weights[idx] > 0.01:
                ticker = self.tickers[idx] if idx < len(self.tickers) else f"Stock_{idx}"
                lines.append(f"  {ticker}: {stock_weights[idx]:.1%}")
        
        return "\n".join(lines)
