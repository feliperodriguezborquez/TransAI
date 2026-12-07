"""
TransAI: GRPO-based Model-Based RL for Chilean Markets

A novel financial prediction system using Group Relative Policy Optimization (GRPO)
with a Probabilistic Transformer World Model for portfolio management.

Architecture:
    1. Probabilistic Transformer World Model (outputs μ, σ distributions)
    2. GRPO Agent (samples scenarios, optimizes portfolio weights)
    3. Cash Bias injection ("Factor Miedo") for risk aversion
    4. Transfer Learning: Pre-train S&P 500 → Fine-tune IGPA/IPSA
"""

__version__ = "0.1.0"
__author__ = "TransAI Team"

from transai.config import WorldModelConfig, AgentConfig, EnvConfig
