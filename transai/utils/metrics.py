"""
Financial metrics for TransAI.

Risk-adjusted performance measures for evaluating trading strategies.
"""

import numpy as np
from typing import Optional


def sharpe_ratio(
    returns: np.ndarray,
    risk_free_rate: float = 0.0,
    annualization_factor: float = 252,
) -> float:
    """
    Compute Sharpe Ratio.
    
    Sharpe = (E[R] - Rf) / σ(R) * sqrt(annualization)
    
    Args:
        returns: Array of period returns
        risk_free_rate: Risk-free rate (same period as returns)
        annualization_factor: 252 for daily, 12 for monthly
        
    Returns:
        Annualized Sharpe ratio
    """
    if len(returns) < 2:
        return 0.0
    
    excess_returns = returns - risk_free_rate
    mean_return = np.mean(excess_returns)
    std_return = np.std(excess_returns, ddof=1)
    
    if std_return < 1e-8:
        return 0.0
    
    return mean_return / std_return * np.sqrt(annualization_factor)


def sortino_ratio(
    returns: np.ndarray,
    risk_free_rate: float = 0.0,
    annualization_factor: float = 252,
) -> float:
    """
    Compute Sortino Ratio.
    
    Like Sharpe, but only penalizes downside volatility.
    Sortino = (E[R] - Rf) / σ_down(R) * sqrt(annualization)
    
    Args:
        returns: Array of period returns
        risk_free_rate: Risk-free rate
        annualization_factor: Annualization factor
        
    Returns:
        Annualized Sortino ratio
    """
    if len(returns) < 2:
        return 0.0
    
    excess_returns = returns - risk_free_rate
    mean_return = np.mean(excess_returns)
    
    # Downside deviation: std of negative returns only
    downside_returns = excess_returns[excess_returns < 0]
    
    if len(downside_returns) < 1:
        return float('inf') if mean_return > 0 else 0.0
    
    downside_std = np.std(downside_returns, ddof=1)
    
    if downside_std < 1e-8:
        return float('inf') if mean_return > 0 else 0.0
    
    return mean_return / downside_std * np.sqrt(annualization_factor)


def max_drawdown(
    returns: np.ndarray,
    prices: Optional[np.ndarray] = None,
) -> float:
    """
    Compute Maximum Drawdown.
    
    Maximum peak-to-trough decline.
    
    Args:
        returns: Array of period returns (used to compute cumulative)
        prices: Optional price series (used directly if provided)
        
    Returns:
        Maximum drawdown as positive fraction (e.g., 0.2 = 20% drawdown)
    """
    if prices is None:
        # Compute cumulative from returns
        cumulative = np.cumprod(1 + returns)
    else:
        cumulative = prices
    
    # Running maximum
    running_max = np.maximum.accumulate(cumulative)
    
    # Drawdown from peak
    drawdown = (running_max - cumulative) / running_max
    
    return np.max(drawdown)


def calmar_ratio(
    returns: np.ndarray,
    annualization_factor: float = 252,
) -> float:
    """
    Compute Calmar Ratio.
    
    Calmar = Annualized Return / Max Drawdown
    
    Args:
        returns: Array of period returns
        annualization_factor: Annualization factor
        
    Returns:
        Calmar ratio (higher is better)
    """
    if len(returns) < 2:
        return 0.0
    
    # Annualized return
    total_return = np.prod(1 + returns) - 1
    n_periods = len(returns)
    annualized_return = (1 + total_return) ** (annualization_factor / n_periods) - 1
    
    # Max drawdown
    mdd = max_drawdown(returns)
    
    if mdd < 1e-8:
        return float('inf') if annualized_return > 0 else 0.0
    
    return annualized_return / mdd


def information_ratio(
    returns: np.ndarray,
    benchmark_returns: np.ndarray,
    annualization_factor: float = 252,
) -> float:
    """
    Compute Information Ratio.
    
    IR = (E[R] - E[Rb]) / σ(R - Rb)
    
    Measures risk-adjusted outperformance vs benchmark.
    
    Args:
        returns: Strategy returns
        benchmark_returns: Benchmark returns
        annualization_factor: Annualization factor
        
    Returns:
        Information ratio
    """
    if len(returns) != len(benchmark_returns) or len(returns) < 2:
        return 0.0
    
    active_returns = returns - benchmark_returns
    
    return sharpe_ratio(active_returns, risk_free_rate=0.0, 
                       annualization_factor=annualization_factor)


def win_rate(returns: np.ndarray) -> float:
    """
    Compute win rate (percentage of positive returns).
    
    Args:
        returns: Array of period returns
        
    Returns:
        Win rate as fraction [0, 1]
    """
    if len(returns) == 0:
        return 0.0
    
    return np.mean(returns > 0)


def profit_factor(returns: np.ndarray) -> float:
    """
    Compute profit factor.
    
    Profit Factor = Sum of Gains / Sum of Losses
    
    Args:
        returns: Array of period returns
        
    Returns:
        Profit factor (>1 is profitable)
    """
    gains = returns[returns > 0].sum()
    losses = abs(returns[returns < 0].sum())
    
    if losses < 1e-8:
        return float('inf') if gains > 0 else 0.0
    
    return gains / losses


def compute_all_metrics(
    returns: np.ndarray,
    benchmark_returns: Optional[np.ndarray] = None,
    risk_free_rate: float = 0.0,
) -> dict:
    """
    Compute all performance metrics.
    
    Args:
        returns: Strategy returns
        benchmark_returns: Optional benchmark returns
        risk_free_rate: Risk-free rate
        
    Returns:
        Dictionary with all metrics
    """
    metrics = {
        'total_return': float(np.prod(1 + returns) - 1),
        'annualized_return': float((np.prod(1 + returns) ** (252 / len(returns)) - 1) if len(returns) > 0 else 0),
        'volatility': float(np.std(returns) * np.sqrt(252)) if len(returns) > 1 else 0,
        'sharpe_ratio': float(sharpe_ratio(returns, risk_free_rate)),
        'sortino_ratio': float(sortino_ratio(returns, risk_free_rate)),
        'max_drawdown': float(max_drawdown(returns)),
        'calmar_ratio': float(calmar_ratio(returns)),
        'win_rate': float(win_rate(returns)),
        'profit_factor': float(profit_factor(returns)),
    }
    
    if benchmark_returns is not None:
        metrics['information_ratio'] = float(
            information_ratio(returns, benchmark_returns)
        )
        metrics['alpha'] = float(np.mean(returns) - np.mean(benchmark_returns)) * 252
    
    return metrics
