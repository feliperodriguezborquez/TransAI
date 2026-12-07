"""
Baseline comparison strategies for TransAI.

Implements classic portfolio allocation strategies to benchmark against:
1. Equal Weight (1/N): Allocate equally across all stocks
2. Buy and Hold: Invest once and hold (benchmark index)
3. Momentum: Simple trend-following strategy
4. Mean-Variance (Markowitz): Classic optimization

These baselines serve as sanity checks - if TransAI can't beat them,
something is wrong with the RL training.
"""

import numpy as np
from typing import Optional, Tuple, List
from dataclasses import dataclass


@dataclass
class BacktestResult:
    """Container for backtest results."""
    
    # Daily returns
    returns: np.ndarray
    
    # Cumulative returns (equity curve)
    equity_curve: np.ndarray
    
    # Portfolio weights over time [n_days, n_stocks]
    weights_history: np.ndarray
    
    # Strategy name
    name: str
    
    # Transaction costs incurred
    total_costs: float = 0.0


def equal_weight_strategy(
    returns: np.ndarray,
    masks: np.ndarray,
    rebalance_freq: int = 20,
    transaction_cost_bps: float = 10.0,
) -> BacktestResult:
    """
    Equal Weight (1/N) Portfolio Strategy.
    
    Allocates capital equally across all available stocks.
    Rebalances periodically to maintain equal weights.
    
    This is a surprisingly strong baseline that many active
    strategies fail to beat consistently.
    
    Args:
        returns: [n_days, n_stocks] daily returns
        masks: [n_days, n_stocks] True = stock not available
        rebalance_freq: Days between rebalancing
        transaction_cost_bps: Transaction cost in basis points
        
    Returns:
        BacktestResult with performance metrics
    """
    n_days, n_stocks = returns.shape
    
    portfolio_returns = np.zeros(n_days)
    weights_history = np.zeros((n_days, n_stocks))
    total_costs = 0.0
    
    prev_weights = np.zeros(n_stocks)
    
    for t in range(n_days):
        # Get available stocks
        available = ~masks[t]
        n_available = available.sum()
        
        if n_available == 0:
            weights = np.zeros(n_stocks)
        else:
            # Check if rebalancing is needed
            if t % rebalance_freq == 0:
                weights = np.zeros(n_stocks)
                weights[available] = 1.0 / n_available
                
                # Calculate transaction cost
                turnover = np.abs(weights - prev_weights).sum()
                cost = turnover * transaction_cost_bps / 10000
                total_costs += cost
                portfolio_returns[t] -= cost
            else:
                weights = prev_weights.copy()
                # Drift weights based on returns
                if t > 0:
                    weights *= (1 + returns[t-1])
                    weight_sum = weights.sum()
                    if weight_sum > 0:
                        weights /= weight_sum
        
        # Calculate portfolio return
        portfolio_returns[t] += (weights * returns[t]).sum()
        weights_history[t] = weights
        prev_weights = weights
    
    # Compute equity curve
    equity_curve = np.cumprod(1 + portfolio_returns)
    
    return BacktestResult(
        returns=portfolio_returns,
        equity_curve=equity_curve,
        weights_history=weights_history,
        name="Equal Weight (1/N)",
        total_costs=total_costs,
    )


def buy_and_hold_strategy(
    returns: np.ndarray,
    masks: np.ndarray,
    initial_weights: Optional[np.ndarray] = None,
) -> BacktestResult:
    """
    Buy and Hold Strategy.
    
    Invests once at the beginning and holds without rebalancing.
    If no initial_weights provided, uses equal weight at start.
    
    This represents the passive benchmark (e.g., holding IPSA index).
    
    Args:
        returns: [n_days, n_stocks] daily returns
        masks: [n_days, n_stocks] True = stock not available
        initial_weights: Optional initial allocation
        
    Returns:
        BacktestResult with performance metrics
    """
    n_days, n_stocks = returns.shape
    
    # Initial allocation
    if initial_weights is None:
        available = ~masks[0]
        n_available = available.sum()
        initial_weights = np.zeros(n_stocks)
        if n_available > 0:
            initial_weights[available] = 1.0 / n_available
    
    portfolio_returns = np.zeros(n_days)
    weights_history = np.zeros((n_days, n_stocks))
    
    weights = initial_weights.copy()
    
    for t in range(n_days):
        # Calculate return with current weights
        portfolio_returns[t] = (weights * returns[t]).sum()
        weights_history[t] = weights.copy()
        
        # Drift weights based on returns (no rebalancing)
        weights *= (1 + returns[t])
        weight_sum = weights.sum()
        if weight_sum > 0:
            weights /= weight_sum
    
    equity_curve = np.cumprod(1 + portfolio_returns)
    
    return BacktestResult(
        returns=portfolio_returns,
        equity_curve=equity_curve,
        weights_history=weights_history,
        name="Buy and Hold",
        total_costs=0.0,
    )


def momentum_strategy(
    returns: np.ndarray,
    masks: np.ndarray,
    lookback: int = 20,
    top_n: int = 5,
    rebalance_freq: int = 5,
    transaction_cost_bps: float = 10.0,
) -> BacktestResult:
    """
    Simple Momentum Strategy.
    
    Invests in the top N stocks by recent performance.
    Classic trend-following approach.
    
    Args:
        returns: [n_days, n_stocks] daily returns
        masks: [n_days, n_stocks] True = stock not available
        lookback: Days to compute momentum
        top_n: Number of top performers to hold
        rebalance_freq: Days between rebalancing
        transaction_cost_bps: Transaction cost in basis points
        
    Returns:
        BacktestResult with performance metrics
    """
    n_days, n_stocks = returns.shape
    
    portfolio_returns = np.zeros(n_days)
    weights_history = np.zeros((n_days, n_stocks))
    total_costs = 0.0
    
    prev_weights = np.zeros(n_stocks)
    
    for t in range(lookback, n_days):
        # Calculate momentum scores
        momentum_scores = np.zeros(n_stocks)
        for i in range(n_stocks):
            if not masks[t, i]:
                # Cumulative return over lookback period
                cum_ret = np.prod(1 + returns[t-lookback:t, i]) - 1
                momentum_scores[i] = cum_ret
            else:
                momentum_scores[i] = -np.inf
        
        if t % rebalance_freq == 0:
            # Select top N stocks
            top_indices = np.argsort(momentum_scores)[-top_n:]
            weights = np.zeros(n_stocks)
            weights[top_indices] = 1.0 / top_n
            
            # Transaction cost
            turnover = np.abs(weights - prev_weights).sum()
            cost = turnover * transaction_cost_bps / 10000
            total_costs += cost
            portfolio_returns[t] -= cost
        else:
            weights = prev_weights.copy()
        
        portfolio_returns[t] += (weights * returns[t]).sum()
        weights_history[t] = weights
        prev_weights = weights
    
    equity_curve = np.cumprod(1 + portfolio_returns)
    
    return BacktestResult(
        returns=portfolio_returns,
        equity_curve=equity_curve,
        weights_history=weights_history,
        name="Momentum",
        total_costs=total_costs,
    )


def mean_variance_strategy(
    returns: np.ndarray,
    masks: np.ndarray,
    lookback: int = 60,
    risk_aversion: float = 1.0,
    rebalance_freq: int = 20,
    transaction_cost_bps: float = 10.0,
) -> BacktestResult:
    """
    Mean-Variance (Markowitz) Optimization.
    
    Classic portfolio optimization that maximizes:
        w'μ - (λ/2) * w'Σw
    
    Where:
        μ = expected returns (historical mean)
        Σ = covariance matrix
        λ = risk aversion parameter
    
    Args:
        returns: [n_days, n_stocks] daily returns
        masks: [n_days, n_stocks] True = stock not available
        lookback: Days for estimating μ and Σ
        risk_aversion: Risk aversion parameter (higher = more conservative)
        rebalance_freq: Days between rebalancing
        transaction_cost_bps: Transaction cost in basis points
        
    Returns:
        BacktestResult with performance metrics
    """
    n_days, n_stocks = returns.shape
    
    portfolio_returns = np.zeros(n_days)
    weights_history = np.zeros((n_days, n_stocks))
    total_costs = 0.0
    
    prev_weights = np.zeros(n_stocks)
    
    for t in range(lookback, n_days):
        if t % rebalance_freq == 0:
            # Get available stocks
            available = ~masks[t]
            n_available = available.sum()
            
            if n_available < 2:
                weights = prev_weights.copy()
            else:
                # Get historical returns for available stocks
                hist_returns = returns[t-lookback:t][:, available]
                
                # Estimate expected returns and covariance
                mu = np.mean(hist_returns, axis=0)
                cov = np.cov(hist_returns.T) + np.eye(n_available) * 1e-6
                
                # Solve for optimal weights (simplified: equal-weight adjusted by Sharpe)
                # Full quadratic programming would require scipy
                try:
                    # Simple approximation: weight by risk-adjusted returns
                    vols = np.sqrt(np.diag(cov))
                    sharpe_approx = mu / (vols + 1e-8)
                    
                    # Only invest in positive expected return stocks
                    sharpe_approx = np.maximum(sharpe_approx, 0)
                    
                    if sharpe_approx.sum() > 0:
                        weights_available = sharpe_approx / sharpe_approx.sum()
                    else:
                        weights_available = np.ones(n_available) / n_available
                    
                    weights = np.zeros(n_stocks)
                    weights[available] = weights_available
                except:
                    weights = np.zeros(n_stocks)
                    weights[available] = 1.0 / n_available
            
            # Transaction cost
            turnover = np.abs(weights - prev_weights).sum()
            cost = turnover * transaction_cost_bps / 10000
            total_costs += cost
            portfolio_returns[t] -= cost
        else:
            weights = prev_weights.copy()
        
        portfolio_returns[t] += (weights * returns[t]).sum()
        weights_history[t] = weights
        prev_weights = weights
    
    equity_curve = np.cumprod(1 + portfolio_returns)
    
    return BacktestResult(
        returns=portfolio_returns,
        equity_curve=equity_curve,
        weights_history=weights_history,
        name="Mean-Variance",
        total_costs=total_costs,
    )


def run_all_baselines(
    returns: np.ndarray,
    masks: np.ndarray,
    transaction_cost_bps: float = 10.0,
) -> List[BacktestResult]:
    """
    Run all baseline strategies for comparison.
    
    Args:
        returns: [n_days, n_stocks] daily returns
        masks: [n_days, n_stocks] True = stock not available
        transaction_cost_bps: Transaction cost in basis points
        
    Returns:
        List of BacktestResult for each strategy
    """
    results = []
    
    results.append(equal_weight_strategy(
        returns, masks, 
        transaction_cost_bps=transaction_cost_bps
    ))
    
    results.append(buy_and_hold_strategy(returns, masks))
    
    results.append(momentum_strategy(
        returns, masks,
        transaction_cost_bps=transaction_cost_bps
    ))
    
    results.append(mean_variance_strategy(
        returns, masks,
        transaction_cost_bps=transaction_cost_bps
    ))
    
    return results


def compare_with_transai(
    transai_returns: np.ndarray,
    baseline_results: List[BacktestResult],
) -> dict:
    """
    Compare TransAI performance against baselines.
    
    Args:
        transai_returns: Daily returns from TransAI agent
        baseline_results: List of baseline BacktestResult
        
    Returns:
        Comparison table as dictionary
    """
    from transai.utils.metrics import compute_all_metrics
    
    comparison = {}
    
    # TransAI metrics
    transai_metrics = compute_all_metrics(transai_returns)
    comparison['TransAI'] = transai_metrics
    
    # Baseline metrics
    for result in baseline_results:
        # Align length
        valid_returns = result.returns[result.returns != 0]
        if len(valid_returns) > 0:
            metrics = compute_all_metrics(valid_returns)
            comparison[result.name] = metrics
    
    return comparison


def print_comparison_table(comparison: dict):
    """Print a formatted comparison table."""
    
    metrics = ['total_return', 'sharpe_ratio', 'sortino_ratio', 'max_drawdown', 'win_rate']
    
    print("\n" + "="*80)
    print("PERFORMANCE COMPARISON")
    print("="*80)
    
    # Header
    header = f"{'Strategy':<20}"
    for metric in metrics:
        header += f"{metric:<15}"
    print(header)
    print("-"*80)
    
    # Rows
    for strategy, data in comparison.items():
        row = f"{strategy:<20}"
        for metric in metrics:
            value = data.get(metric, 0)
            if 'return' in metric or 'rate' in metric:
                row += f"{value:>12.1%}   "
            else:
                row += f"{value:>12.3f}   "
        print(row)
    
    print("="*80)
