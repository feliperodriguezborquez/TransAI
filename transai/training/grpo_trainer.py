"""
GRPO Trainer for TransAI.

This trains the complete agent (World Model + Policy) using
Group Relative Policy Optimization.

Key Differences from Standard RL:
1. Ground truth only for reward (never for planning)
2. Fear factor inflates uncertainty during sampling
3. Cash bias provides conservative baseline
4. Risk-adjusted utility instead of raw returns
"""

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader
from typing import Dict, Optional, List, Tuple
import numpy as np
from pathlib import Path
import logging
from tqdm import tqdm

from transai.config import AgentConfig, TrainingConfig, WorldModelConfig
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.agent import PortfolioPolicy, GRPOAgent
from transai.env import TransAIEnv

logger = logging.getLogger(__name__)


class GRPOTrainer:
    """
    Trainer for the GRPO Agent.
    
    Training Pipeline:
    1. World Model is pre-trained (see WorldModelTrainer)
    2. Policy is trained using GRPO with frozen World Model
    3. Optionally, World Model is fine-tuned jointly
    
    GRPO Mechanism:
    - Sample N scenarios from World Model
    - Evaluate policy on each scenario
    - Compute group-relative advantage
    - Update policy to favor robust actions
    """
    
    def __init__(
        self,
        agent: GRPOAgent,
        train_config: TrainingConfig,
        device: str = 'cuda' if torch.cuda.is_available() else 'cpu',
    ):
        self.agent = agent.to(device)
        self.config = train_config
        self.device = device
        
        # Separate optimizers for policy and world model
        self.policy_optimizer = optim.AdamW(
            agent.policy.parameters(),
            lr=train_config.learning_rate,
            weight_decay=train_config.weight_decay,
        )
        
        self.world_model_optimizer = optim.AdamW(
            agent.world_model.parameters(),
            lr=train_config.learning_rate * 0.1,  # Slower for stability
            weight_decay=train_config.weight_decay,
        )
        
        # Tracking
        self.policy_losses = []
        self.kl_losses = []
        self.returns = []
        self.episode_rewards = []
    
    def train_step(
        self,
        x: torch.Tensor,
        y: torch.Tensor,
        mask: torch.Tensor,
        update_world_model: bool = False,
    ) -> Dict[str, float]:
        """
        Single training step.
        
        Args:
            x: Market data [batch, n_stocks, seq_len, n_features]
            y: Ground truth returns [batch, n_stocks, horizon, 1]
            mask: Stock mask [batch, n_stocks]
            update_world_model: Whether to update World Model
            
        Returns:
            Dictionary with loss values
        """
        self.agent.train()
        
        # Clear gradients
        self.policy_optimizer.zero_grad()
        if update_world_model:
            self.world_model_optimizer.zero_grad()
        
        # Compute GRPO loss
        loss_dict = self.agent.compute_grpo_loss(x, y, mask)
        
        total_loss = loss_dict['total_loss']
        
        # Backward
        total_loss.backward()
        
        # Gradient clipping
        torch.nn.utils.clip_grad_norm_(self.agent.parameters(), 1.0)
        
        # Update
        self.policy_optimizer.step()
        if update_world_model:
            self.world_model_optimizer.step()
        
        return {k: v.item() if isinstance(v, torch.Tensor) else v 
                for k, v in loss_dict.items()}
    
    def train_epoch(
        self,
        dataloader: DataLoader,
        update_world_model: bool = False,
    ) -> Dict[str, float]:
        """Train for one epoch."""
        
        epoch_losses = {
            'total_loss': 0.0,
            'policy_loss': 0.0,
            'kl_loss': 0.0,
            'actual_return': 0.0,
            'expected_return': 0.0,
        }
        n_batches = 0
        
        for batch in tqdm(dataloader, desc="Training GRPO", leave=False):
            x = batch['x'].to(self.device)
            y = batch['y'].to(self.device)
            mask = batch['mask'].to(self.device)
            
            step_losses = self.train_step(x, y, mask, update_world_model)
            
            for k in epoch_losses:
                if k in step_losses:
                    epoch_losses[k] += step_losses[k]
            n_batches += 1
        
        # Average
        for k in epoch_losses:
            epoch_losses[k] /= n_batches
        
        return epoch_losses
    
    @torch.no_grad()
    def evaluate(
        self,
        env: TransAIEnv,
        n_episodes: int = 10,
    ) -> Dict[str, float]:
        """
        Evaluate agent in environment.
        
        Args:
            env: Trading environment
            n_episodes: Number of episodes to run
            
        Returns:
            Dictionary with evaluation metrics
        """
        self.agent.eval()
        
        episode_returns = []
        episode_sharpes = []
        
        for _ in range(n_episodes):
            state = env.reset()
            done = False
            episode_return = 0.0
            daily_returns = []
            
            while not done:
                # Get tensor state
                ohlcv, mask, macro = env.get_tensor_state(self.device)
                
                # Get action
                action = self.agent.act(ohlcv, mask, deterministic=True)
                action_np = action.squeeze(0).cpu().numpy()
                
                # Step environment
                result = env.step(action_np)
                
                episode_return += result.info.get('portfolio_return', 0.0)
                daily_returns.append(result.info.get('portfolio_return', 0.0))
                
                done = result.done
            
            episode_returns.append(episode_return)
            
            # Compute Sharpe ratio
            if len(daily_returns) > 1:
                returns_array = np.array(daily_returns)
                sharpe = np.mean(returns_array) / (np.std(returns_array) + 1e-8) * np.sqrt(252)
                episode_sharpes.append(sharpe)
        
        return {
            'mean_return': np.mean(episode_returns),
            'std_return': np.std(episode_returns),
            'mean_sharpe': np.mean(episode_sharpes) if episode_sharpes else 0.0,
            'max_return': np.max(episode_returns),
            'min_return': np.min(episode_returns),
        }
    
    def train(
        self,
        train_loader: DataLoader,
        val_loader: DataLoader,
        env: Optional[TransAIEnv] = None,
        n_epochs: int = 100,
        update_world_model_after: int = 50,
        checkpoint_dir: Optional[Path] = None,
    ) -> Dict[str, List]:
        """
        Full GRPO training loop.
        
        Args:
            train_loader: Training data
            val_loader: Validation data
            env: Optional environment for evaluation
            n_epochs: Number of epochs
            update_world_model_after: Start updating World Model after this epoch
            checkpoint_dir: Directory for checkpoints
            
        Returns:
            Training history
        """
        logger.info(f"Starting GRPO training for {n_epochs} epochs")
        
        if checkpoint_dir:
            checkpoint_dir = Path(checkpoint_dir)
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
        
        history = {
            'policy_loss': [],
            'kl_loss': [],
            'actual_return': [],
            'eval_return': [],
            'eval_sharpe': [],
        }
        
        best_sharpe = float('-inf')
        
        for epoch in range(n_epochs):
            # Train
            update_wm = epoch >= update_world_model_after
            epoch_losses = self.train_epoch(train_loader, update_world_model=update_wm)
            
            # Track
            history['policy_loss'].append(epoch_losses['policy_loss'])
            history['kl_loss'].append(epoch_losses['kl_loss'])
            history['actual_return'].append(epoch_losses['actual_return'])
            
            # Evaluate in environment
            if env is not None and (epoch + 1) % 10 == 0:
                eval_metrics = self.evaluate(env, n_episodes=5)
                history['eval_return'].append(eval_metrics['mean_return'])
                history['eval_sharpe'].append(eval_metrics['mean_sharpe'])
                
                logger.info(
                    f"Epoch {epoch+1} | "
                    f"Policy Loss: {epoch_losses['policy_loss']:.4f} | "
                    f"Return: {eval_metrics['mean_return']:.4f} | "
                    f"Sharpe: {eval_metrics['mean_sharpe']:.2f}"
                )
                
                # Save best model
                if eval_metrics['mean_sharpe'] > best_sharpe:
                    best_sharpe = eval_metrics['mean_sharpe']
                    if checkpoint_dir:
                        self.save_checkpoint(checkpoint_dir / "best_agent.pt")
            else:
                logger.info(
                    f"Epoch {epoch+1} | "
                    f"Policy Loss: {epoch_losses['policy_loss']:.4f} | "
                    f"Actual Return: {epoch_losses['actual_return']:.4f}"
                )
        
        return history
    
    def save_checkpoint(self, path: Path):
        """Save agent checkpoint."""
        torch.save({
            'world_model_state': self.agent.world_model.state_dict(),
            'policy_state': self.agent.policy.state_dict(),
            'policy_optimizer': self.policy_optimizer.state_dict(),
            'wm_optimizer': self.world_model_optimizer.state_dict(),
            'history': {
                'policy_losses': self.policy_losses,
                'kl_losses': self.kl_losses,
                'returns': self.returns,
            }
        }, path)
        logger.info(f"Saved agent checkpoint to {path}")
    
    def load_checkpoint(self, path: Path):
        """Load agent checkpoint."""
        checkpoint = torch.load(path, map_location=self.device)
        self.agent.world_model.load_state_dict(checkpoint['world_model_state'])
        self.agent.policy.load_state_dict(checkpoint['policy_state'])
        self.policy_optimizer.load_state_dict(checkpoint['policy_optimizer'])
        self.world_model_optimizer.load_state_dict(checkpoint['wm_optimizer'])
        logger.info(f"Loaded agent checkpoint from {path}")
