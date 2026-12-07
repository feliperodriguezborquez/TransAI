"""
World Model pre-training for TransAI.

The World Model is trained FIRST, before the GRPO agent.
This is the "learn the physics" phase.

Training Strategy:
1. Pre-train on S&P 500 (learn universal market dynamics)
2. Fine-tune on Chilean markets (adapt to local patterns)
"""

import torch
import torch.nn as nn
import torch.optim as optim
from torch.utils.data import DataLoader, Dataset
from typing import Dict, Optional, List, Tuple
import numpy as np
from pathlib import Path
import logging
from tqdm import tqdm

from transai.config import WorldModelConfig, TrainingConfig, DataConfig
from transai.models.world_model import ProbabilisticWorldModel
from transai.models.world_model.heads import quantile_loss

logger = logging.getLogger(__name__)


class TimeSeriesDataset(Dataset):
    """
    Dataset for World Model training.
    
    Each sample contains:
    - Input: Historical OHLCV sequence [n_stocks, seq_len, n_features]
    - Target: Future returns [n_stocks, horizon, 1]
    - Mask: Stock availability [n_stocks]
    """
    
    def __init__(
        self,
        ohlcv_data: np.ndarray,
        returns_data: np.ndarray,
        masks: np.ndarray,
        seq_len: int,
        horizon: int,
    ):
        """
        Args:
            ohlcv_data: [n_dates, n_stocks, n_features]
            returns_data: [n_dates, n_stocks]
            masks: [n_dates, n_stocks]
            seq_len: Input sequence length
            horizon: Prediction horizon
        """
        self.ohlcv = ohlcv_data
        self.returns = returns_data
        self.masks = masks
        self.seq_len = seq_len
        self.horizon = horizon
        
        # Valid indices: need seq_len history and horizon future
        self.valid_indices = list(range(seq_len, len(ohlcv_data) - horizon))
    
    def __len__(self) -> int:
        return len(self.valid_indices)
    
    def __getitem__(self, idx: int) -> Dict[str, torch.Tensor]:
        t = self.valid_indices[idx]
        
        # Input: [n_stocks, seq_len, n_features]
        x = self.ohlcv[t - self.seq_len:t].transpose(1, 0, 2)
        
        # Target: [n_stocks, horizon, 1]
        y = self.returns[t:t + self.horizon].transpose(1, 0)[..., np.newaxis]
        
        # Mask: [n_stocks]
        mask = self.masks[t]
        
        return {
            'x': torch.from_numpy(x).float(),
            'y': torch.from_numpy(y).float(),
            'mask': torch.from_numpy(mask).bool(),
        }


class WorldModelTrainer:
    """
    Trainer for the Probabilistic World Model.
    
    Handles:
    - Pre-training on S&P 500
    - Fine-tuning on Chilean markets
    - Early stopping
    - Model checkpointing
    """
    
    def __init__(
        self,
        model: ProbabilisticWorldModel,
        train_config: TrainingConfig,
        device: str = 'cuda' if torch.cuda.is_available() else 'cpu',
    ):
        self.model = model.to(device)
        self.config = train_config
        self.device = device
        
        # Optimizer
        self.optimizer = optim.AdamW(
            model.parameters(),
            lr=train_config.learning_rate,
            weight_decay=train_config.weight_decay,
        )
        
        # Learning rate scheduler
        self.scheduler = optim.lr_scheduler.CosineAnnealingLR(
            self.optimizer,
            T_max=train_config.pretrain_epochs,
        )
        
        # Loss function
        if model.output_type == 'gaussian':
            self.loss_fn = self._gaussian_nll_loss
        else:
            self.loss_fn = quantile_loss
        
        # Tracking
        self.train_losses = []
        self.val_losses = []
        self.best_val_loss = float('inf')
        self.patience_counter = 0
    
    def _gaussian_nll_loss(
        self,
        mu: torch.Tensor,
        sigma: torch.Tensor,
        target: torch.Tensor,
        mask: torch.Tensor,
    ) -> torch.Tensor:
        """Gaussian negative log-likelihood loss."""
        
        dist = torch.distributions.Normal(mu, sigma)
        nll = -dist.log_prob(target)
        
        # Mask invalid stocks
        if mask is not None:
            mask_expanded = mask.unsqueeze(-1).unsqueeze(-1)
            nll = nll.masked_fill(mask_expanded, 0.0)
            n_valid = (~mask).sum() * nll.shape[2] * nll.shape[3]
            loss = nll.sum() / (n_valid + 1e-8)
        else:
            loss = nll.mean()
        
        return loss
    
    def train_epoch(
        self,
        dataloader: DataLoader,
    ) -> float:
        """Train for one epoch."""
        
        self.model.train()
        total_loss = 0.0
        n_batches = 0
        
        for batch in tqdm(dataloader, desc="Training", leave=False):
            x = batch['x'].to(self.device)
            y = batch['y'].to(self.device)
            mask = batch['mask'].to(self.device)
            
            self.optimizer.zero_grad()
            
            # Forward pass
            mu, sigma = self.model(x, mask)
            
            # Compute loss
            if self.model.output_type == 'gaussian':
                loss = self._gaussian_nll_loss(mu, sigma, y, mask)
            else:
                # For quantile, need to get raw quantile output
                loss = self.loss_fn(
                    self.model.head(self._get_encoder_output(x, mask)),
                    y,
                    self.model.config.quantiles,
                    mask,
                )
            
            # Backward pass
            loss.backward()
            
            # Gradient clipping
            torch.nn.utils.clip_grad_norm_(self.model.parameters(), 1.0)
            
            self.optimizer.step()
            
            total_loss += loss.item()
            n_batches += 1
        
        return total_loss / n_batches
    
    def _get_encoder_output(
        self,
        x: torch.Tensor,
        mask: torch.Tensor,
    ) -> torch.Tensor:
        """Get encoder output for quantile loss."""
        # This mirrors the forward pass but returns intermediate output
        batch, n_stocks, seq_len, n_features = x.shape
        
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        
        if self.model.revin is not None:
            x_flat, _ = self.model.revin(x_flat, mode='norm')
        
        x_patches = self.model.patch_embed(x_flat)
        x_patches = x_patches.transpose(0, 1)
        x_patches = self.model.pos_encoding(x_patches)
        x_patches = x_patches.transpose(0, 1)
        
        for encoder_layer in self.model.temporal_encoder:
            x_patches = encoder_layer(x_patches)
        
        x_pooled = x_patches.view(batch * n_stocks, -1)
        x_pooled = self.model.temporal_pool(x_pooled)
        
        stock_repr = x_pooled.view(batch, n_stocks, -1)
        stock_repr = self.model.cross_stock_attn(stock_repr, mask)
        
        return stock_repr
    
    @torch.no_grad()
    def validate(
        self,
        dataloader: DataLoader,
    ) -> float:
        """Validate the model."""
        
        self.model.eval()
        total_loss = 0.0
        n_batches = 0
        
        for batch in tqdm(dataloader, desc="Validating", leave=False):
            x = batch['x'].to(self.device)
            y = batch['y'].to(self.device)
            mask = batch['mask'].to(self.device)
            
            mu, sigma = self.model(x, mask)
            
            if self.model.output_type == 'gaussian':
                loss = self._gaussian_nll_loss(mu, sigma, y, mask)
            else:
                loss = self.loss_fn(
                    self.model.head(self._get_encoder_output(x, mask)),
                    y,
                    self.model.config.quantiles,
                    mask,
                )
            
            total_loss += loss.item()
            n_batches += 1
        
        return total_loss / n_batches
    
    def train(
        self,
        train_loader: DataLoader,
        val_loader: DataLoader,
        n_epochs: int,
        checkpoint_dir: Optional[Path] = None,
    ) -> Dict[str, List[float]]:
        """
        Full training loop.
        
        Args:
            train_loader: Training data loader
            val_loader: Validation data loader
            n_epochs: Number of epochs
            checkpoint_dir: Directory to save checkpoints
            
        Returns:
            Dictionary with training history
        """
        logger.info(f"Starting training for {n_epochs} epochs")
        
        if checkpoint_dir:
            checkpoint_dir = Path(checkpoint_dir)
            checkpoint_dir.mkdir(parents=True, exist_ok=True)
        
        for epoch in range(n_epochs):
            # Train
            train_loss = self.train_epoch(train_loader)
            self.train_losses.append(train_loss)
            
            # Validate
            val_loss = self.validate(val_loader)
            self.val_losses.append(val_loss)
            
            # Step scheduler
            self.scheduler.step()
            
            # Logging
            logger.info(
                f"Epoch {epoch+1}/{n_epochs} | "
                f"Train Loss: {train_loss:.4f} | "
                f"Val Loss: {val_loss:.4f} | "
                f"LR: {self.scheduler.get_last_lr()[0]:.6f}"
            )
            
            # Early stopping check
            if val_loss < self.best_val_loss:
                self.best_val_loss = val_loss
                self.patience_counter = 0
                
                # Save best model
                if checkpoint_dir:
                    self.save_checkpoint(checkpoint_dir / "best_model.pt")
            else:
                self.patience_counter += 1
                
                if self.patience_counter >= self.config.patience:
                    logger.info(f"Early stopping at epoch {epoch+1}")
                    break
        
        return {
            'train_losses': self.train_losses,
            'val_losses': self.val_losses,
        }
    
    def save_checkpoint(self, path: Path):
        """Save model checkpoint."""
        torch.save({
            'model_state_dict': self.model.state_dict(),
            'optimizer_state_dict': self.optimizer.state_dict(),
            'scheduler_state_dict': self.scheduler.state_dict(),
            'train_losses': self.train_losses,
            'val_losses': self.val_losses,
            'best_val_loss': self.best_val_loss,
        }, path)
        logger.info(f"Saved checkpoint to {path}")
    
    def load_checkpoint(self, path: Path):
        """Load model checkpoint."""
        checkpoint = torch.load(path, map_location=self.device)
        self.model.load_state_dict(checkpoint['model_state_dict'])
        self.optimizer.load_state_dict(checkpoint['optimizer_state_dict'])
        self.scheduler.load_state_dict(checkpoint['scheduler_state_dict'])
        self.train_losses = checkpoint['train_losses']
        self.val_losses = checkpoint['val_losses']
        self.best_val_loss = checkpoint['best_val_loss']
        logger.info(f"Loaded checkpoint from {path}")
    
    def freeze_base_layers(self):
        """
        Freeze base layers for transfer learning.
        
        Freezes: Patch embedding, positional encoding, temporal encoder
        Keeps trainable: Cross-stock attention, output head
        """
        # Freeze patch embedding
        for param in self.model.patch_embed.parameters():
            param.requires_grad = False
        
        # Freeze positional encoding (if it has parameters)
        for param in self.model.pos_encoding.parameters():
            param.requires_grad = False
        
        # Freeze temporal encoder
        for param in self.model.temporal_encoder.parameters():
            param.requires_grad = False
        
        # Freeze temporal pooling
        for param in self.model.temporal_pool.parameters():
            param.requires_grad = False
        
        logger.info("Froze base layers for fine-tuning")
        
        # Update optimizer to only optimize unfrozen parameters
        trainable_params = [p for p in self.model.parameters() if p.requires_grad]
        self.optimizer = optim.AdamW(
            trainable_params,
            lr=self.config.learning_rate * 0.1,  # Lower LR for fine-tuning
            weight_decay=self.config.weight_decay,
        )
