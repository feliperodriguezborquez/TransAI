"""
GDPO Trainer for TransAI.

Trains the GDPOAgent with multi-objective reward optimization.
"""

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader
from typing import Dict, Optional, List
from pathlib import Path
from tqdm import tqdm
import logging
import numpy as np

from transai.config import TrainingConfig
from transai.models.agent.gdpo import GDPOAgent, GDPOConfig
from transai.env.trading_env import TransAIEnv
from transai.utils.metrics import compute_all_metrics

logger = logging.getLogger(__name__)


class GDPOTrainer:
    """
    Trainer for GDPO agent with multi-objective optimization.
    
    Key differences from GRPOTrainer:
    1. Tracks per-reward advantages in logging
    2. Supports reward weight scheduling
    3. Better handling of conflicting objectives
    """
    
    def __init__(
        self,
        agent: GDPOAgent,
        config: TrainingConfig,
        device: str = 'cpu',
    ):
        self.agent = agent.to(device)
        self.config = config
        self.device = device
        
        # Separate optimizers for policy and world model
        self.policy_optimizer = optim.AdamW(
            agent.policy.parameters(),
            lr=config.learning_rate,
            weight_decay=config.weight_decay,
        )
        
        self.world_model_optimizer = optim.AdamW(
            agent.world_model.parameters(),
            lr=config.learning_rate * 0.1,  # Lower LR for world model
            weight_decay=config.weight_decay,
        )
        
        # Track metrics history
        self.history = {
            'policy_loss': [],
            'kl_loss': [],
            'actual_return': [],
            'actual_sharpe': [],
            'max_drawdown': [],
            'advantage_return': [],
            'advantage_sharpe': [],
            'advantage_drawdown': [],
        }
    
    def train_step(
        self,
        batch: Dict[str, torch.Tensor],
        update_world_model: bool = True,
    ) -> Dict[str, float]:
        """Single GDPO training step."""
        self.agent.train()
        
        x = batch['x'].to(self.device)
        y = batch['y'].to(self.device)
        mask = batch['mask'].to(self.device)
        
        # Get previous weights if available (for turnover tracking)
        prev_weights = batch.get('prev_weights', None)
        if prev_weights is not None:
            prev_weights = prev_weights.to(self.device)
        
        # Compute GDPO loss
        losses = self.agent.compute_gdpo_loss(
            x=x,
            ground_truth_returns=y,
            stock_mask=mask,
            prev_weights=prev_weights,
        )
        
        # Update policy
        self.policy_optimizer.zero_grad()
        losses['policy_loss'].backward(retain_graph=update_world_model)
        torch.nn.utils.clip_grad_norm_(self.agent.policy.parameters(), 1.0)
        self.policy_optimizer.step()
        
        # Optionally update world model
        if update_world_model:
            self.world_model_optimizer.zero_grad()
            losses['kl_loss'].backward()
            torch.nn.utils.clip_grad_norm_(self.agent.world_model.parameters(), 1.0)
            self.world_model_optimizer.step()
        
        return {k: v.item() if isinstance(v, torch.Tensor) else v 
                for k, v in losses.items()}
    
    def train_epoch(
        self,
        train_loader: DataLoader,
        update_world_model: bool = True,
    ) -> Dict[str, float]:
        """Train for one epoch."""
        epoch_metrics = {k: [] for k in self.history.keys()}
        
        pbar = tqdm(train_loader, desc="Training GDPO")
        for batch in pbar:
            step_metrics = self.train_step(batch, update_world_model)
            
            for k, v in step_metrics.items():
                if k in epoch_metrics:
                    epoch_metrics[k].append(v)
            
            # Update progress bar
            pbar.set_postfix({
                'ret': f"{step_metrics.get('actual_return', 0):.3f}",
                'sharpe': f"{step_metrics.get('actual_sharpe', 0):.3f}",
                'dd': f"{step_metrics.get('max_drawdown', 0):.3f}",
            })
        
        return {k: np.mean(v) if v else 0.0 for k, v in epoch_metrics.items()}
    
    def evaluate(
        self,
        env: TransAIEnv,
        n_episodes: int = 3,
    ) -> Dict[str, float]:
        """Evaluate agent in environment."""
        self.agent.eval()
        
        all_returns = []
        
        for _ in range(n_episodes):
            state = env.reset()
            episode_returns = []
            done = False
            prev_weights = None
            
            while not done:
                with torch.no_grad():
                    x = state.to_tensor().unsqueeze(0).to(self.device)
                    mask = state.mask_tensor().unsqueeze(0).to(self.device)
                    
                    if prev_weights is not None:
                        prev_weights_t = prev_weights.unsqueeze(0).to(self.device)
                    else:
                        prev_weights_t = None
                    
                    weights = self.agent.act(x, mask, prev_weights_t)
                    prev_weights = weights.squeeze(0).cpu()
                
                result = env.step(weights.squeeze(0).cpu().numpy())
                episode_returns.append(result.info.get('raw_return', 0))
                state = result.state
                done = result.done
            
            all_returns.extend(episode_returns)
        
        returns_array = np.array(all_returns)
        metrics = compute_all_metrics(returns_array)
        
        return {
            'eval_mean_return': metrics['total_return'],
            'eval_sharpe': metrics['sharpe_ratio'],
            'eval_max_drawdown': metrics['max_drawdown'],
        }
    
    def train(
        self,
        train_loader: DataLoader,
        val_loader: Optional[DataLoader] = None,
        env: Optional[TransAIEnv] = None,
        n_epochs: int = 100,
        update_world_model_after: int = 50,
        checkpoint_dir: Optional[Path] = None,
    ) -> Dict[str, List[float]]:
        """
        Full GDPO training loop.
        
        Args:
            train_loader: Training data
            val_loader: Validation data (optional)
            env: Trading environment for evaluation (optional)
            n_epochs: Number of epochs
            update_world_model_after: Start updating world model after this epoch
            checkpoint_dir: Directory to save checkpoints
        """
        logger.info(f"Starting GDPO training for {n_epochs} epochs")
        
        best_sharpe = -float('inf')
        
        for epoch in range(n_epochs):
            update_wm = epoch >= update_world_model_after
            
            epoch_metrics = self.train_epoch(train_loader, update_world_model=update_wm)
            
            # Log
            logger.info(
                f"Epoch {epoch+1} | "
                f"Return: {epoch_metrics.get('actual_return', 0):.3f} | "
                f"Sharpe: {epoch_metrics.get('actual_sharpe', 0):.3f} | "
                f"Drawdown: {epoch_metrics.get('max_drawdown', 0):.3f}"
            )
            
            # Track history
            for k, v in epoch_metrics.items():
                if k in self.history:
                    self.history[k].append(v)
            
            # Evaluate periodically
            if env is not None and (epoch + 1) % 10 == 0:
                eval_metrics = self.evaluate(env)
                logger.info(
                    f"  Eval | Return: {eval_metrics['eval_mean_return']:.3f} | "
                    f"Sharpe: {eval_metrics['eval_sharpe']:.3f}"
                )
                
                # Save best model by Sharpe
                if eval_metrics['eval_sharpe'] > best_sharpe:
                    best_sharpe = eval_metrics['eval_sharpe']
                    if checkpoint_dir is not None:
                        self._save_checkpoint(checkpoint_dir / 'best_gdpo_agent.pt')
        
        return self.history
    
    def _save_checkpoint(self, path: Path):
        """Save agent checkpoint."""
        path.parent.mkdir(parents=True, exist_ok=True)
        
        checkpoint = {
            'world_model_state': self.agent.world_model.state_dict(),
            'policy_state': self.agent.policy.state_dict(),
            'policy_optimizer': self.policy_optimizer.state_dict(),
            'world_model_optimizer': self.world_model_optimizer.state_dict(),
            'reward_normalizer': {
                'running_mean': self.agent.reward_normalizer.running_mean,
                'running_var': self.agent.reward_normalizer.running_var,
            },
        }
        
        torch.save(checkpoint, path)
        logger.info(f"Saved GDPO checkpoint to {path}")
