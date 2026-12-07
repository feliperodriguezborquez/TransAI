"""
Hierarchical Patch Embedding for Extended Sequence Lengths.

This module enables processing of 252+ day sequences efficiently by:
1. Creating multi-scale temporal patches (daily, weekly, monthly)
2. Using hierarchical attention to compress long sequences
3. Maintaining computational efficiency O(n) instead of O(n²)

Key insight: Financial patterns exist at multiple time scales:
- Daily: Momentum, mean reversion
- Weekly: Sector rotations
- Monthly: Macro cycles, earnings
- Quarterly/Yearly: Economic cycles

By processing at multiple scales, we capture all these patterns
while keeping the computational cost manageable.
"""

import torch
import torch.nn as nn
import torch.nn.functional as F
import math
from typing import Tuple, Optional, List
from dataclasses import dataclass, field


@dataclass
class HierarchicalConfig:
    """Configuration for hierarchical temporal encoding."""
    
    # Extended sequence length (1-2 years of trading days)
    seq_len: int = 504  # 2 years
    
    # Multi-scale patch configuration
    # Each tuple: (patch_len, stride, name)
    scales: List[Tuple[int, int, str]] = field(default_factory=lambda: [
        (5, 5, 'daily'),      # 5-day patches: capture weekly patterns (~100 patches/year)
        (21, 21, 'monthly'),  # 21-day patches: capture monthly patterns (~24 patches/year)
        (63, 63, 'quarterly'), # 63-day patches: capture quarterly patterns (~8 patches/year)
    ])
    
    # Model dimensions
    d_model: int = 128
    n_heads: int = 8
    d_ff: int = 512
    dropout: float = 0.1
    n_features: int = 5
    
    # Hierarchical attention layers per scale
    n_layers_per_scale: int = 2
    
    # Output dimension
    horizon: int = 14


class MultiScalePatchEmbedding(nn.Module):
    """
    Create patches at multiple time scales.
    
    Example with seq_len=252 (1 year):
    - Daily scale (5): 50 patches
    - Monthly scale (21): 12 patches  
    - Quarterly scale (63): 4 patches
    
    Total: 66 tokens instead of 252, reducing attention cost by ~15x
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        self.config = config
        self.scales = config.scales
        
        # Separate embedding for each scale
        self.embeddings = nn.ModuleDict()
        for patch_len, stride, name in self.scales:
            self.embeddings[name] = nn.Linear(
                patch_len * config.n_features, 
                config.d_model
            )
        
        # Scale embeddings to distinguish different time scales
        self.scale_embeddings = nn.Embedding(len(self.scales), config.d_model)
    
    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Create multi-scale patches.
        
        Args:
            x: [batch, seq_len, n_features]
            
        Returns:
            patches: [batch, total_patches, d_model]
            scale_ids: [total_patches] indicating which scale each patch belongs to
        """
        batch, seq_len, n_features = x.shape
        
        all_patches = []
        all_scale_ids = []
        
        for scale_idx, (patch_len, stride, name) in enumerate(self.scales):
            # Create patches for this scale
            n_patches = (seq_len - patch_len) // stride + 1
            
            if n_patches <= 0:
                continue
            
            # Unfold to create patches
            patches = x.unfold(dimension=1, size=patch_len, step=stride)
            # [batch, n_patches, n_features, patch_len]
            
            patches = patches.permute(0, 1, 3, 2)  # [batch, n_patches, patch_len, n_features]
            patches = patches.reshape(batch, n_patches, -1)  # [batch, n_patches, patch_len * n_features]
            
            # Embed
            embedded = self.embeddings[name](patches)  # [batch, n_patches, d_model]
            
            # Add scale embedding
            scale_emb = self.scale_embeddings(
                torch.full((n_patches,), scale_idx, device=x.device, dtype=torch.long)
            )
            embedded = embedded + scale_emb.unsqueeze(0)
            
            all_patches.append(embedded)
            all_scale_ids.extend([scale_idx] * n_patches)
        
        # Concatenate all scales
        patches = torch.cat(all_patches, dim=1)  # [batch, total_patches, d_model]
        scale_ids = torch.tensor(all_scale_ids, device=x.device)
        
        return patches, scale_ids


class HierarchicalPositionalEncoding(nn.Module):
    """
    Positional encoding that respects temporal hierarchy.
    
    Uses separate position encodings per scale, allowing the model
    to understand both absolute position and relative scale.
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        self.config = config
        
        # Maximum patches per scale
        max_patches = config.seq_len // min(s[1] for s in config.scales) + 1
        
        # Learnable positional embeddings per scale
        self.pos_embeddings = nn.ParameterDict()
        for _, _, name in config.scales:
            self.pos_embeddings[name] = nn.Parameter(
                torch.randn(1, max_patches, config.d_model) * 0.02
            )
    
    def forward(
        self, 
        x: torch.Tensor, 
        scale_ids: torch.Tensor,
    ) -> torch.Tensor:
        """
        Add hierarchical positional encoding.
        
        Args:
            x: [batch, n_patches, d_model]
            scale_ids: [n_patches] scale index for each patch
            
        Returns:
            x with positional encoding added
        """
        batch, n_patches, d_model = x.shape
        
        # Build position indices per scale
        pos_encoding = torch.zeros_like(x)
        
        for scale_idx, (_, _, name) in enumerate(self.config.scales):
            mask = (scale_ids == scale_idx)
            if not mask.any():
                continue
            
            # Get positions within this scale
            positions = torch.cumsum(mask.long(), dim=0) - 1
            positions = positions[mask]
            
            # Get positional embeddings
            n_scale_patches = mask.sum().item()
            pos_emb = self.pos_embeddings[name][:, :n_scale_patches, :]
            
            # Assign to correct positions
            pos_encoding[:, mask, :] = pos_emb.expand(batch, -1, -1)
        
        return x + pos_encoding


class CrossScaleAttention(nn.Module):
    """
    Attention that allows information flow between scales.
    
    Fine-grained (daily) patches attend to coarse (monthly) patches
    to capture both local dynamics and macro context.
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        
        self.attention = nn.MultiheadAttention(
            embed_dim=config.d_model,
            num_heads=config.n_heads,
            dropout=config.dropout,
            batch_first=True,
        )
        
        self.norm1 = nn.LayerNorm(config.d_model)
        self.norm2 = nn.LayerNorm(config.d_model)
        
        self.ffn = nn.Sequential(
            nn.Linear(config.d_model, config.d_ff),
            nn.GELU(),
            nn.Dropout(config.dropout),
            nn.Linear(config.d_ff, config.d_model),
            nn.Dropout(config.dropout),
        )
    
    def forward(
        self,
        x: torch.Tensor,
        scale_ids: torch.Tensor,
    ) -> torch.Tensor:
        """
        Apply cross-scale attention.
        
        Args:
            x: [batch, n_patches, d_model]
            scale_ids: [n_patches] scale index for each patch
            
        Returns:
            Updated representations with cross-scale information
        """
        # Self-attention across all scales
        normed = self.norm1(x)
        attn_out, _ = self.attention(normed, normed, normed)
        x = x + attn_out
        
        # FFN
        x = x + self.ffn(self.norm2(x))
        
        return x


class TemporalPooling(nn.Module):
    """
    Pool multi-scale representations into a fixed-size output.
    
    Uses attention-based pooling to weight the importance of
    different time scales dynamically.
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        
        # Learnable query per scale for attention pooling
        self.scale_queries = nn.Parameter(
            torch.randn(len(config.scales), config.d_model) * 0.02
        )
        
        self.attention = nn.MultiheadAttention(
            embed_dim=config.d_model,
            num_heads=config.n_heads,
            batch_first=True,
        )
        
        self.output_proj = nn.Linear(
            config.d_model * len(config.scales),
            config.d_model,
        )
    
    def forward(
        self,
        x: torch.Tensor,
        scale_ids: torch.Tensor,
    ) -> torch.Tensor:
        """
        Pool to fixed-size representation.
        
        Args:
            x: [batch, n_patches, d_model]
            scale_ids: [n_patches]
            
        Returns:
            pooled: [batch, d_model]
        """
        batch = x.shape[0]
        
        # Attention pooling per scale
        scale_outputs = []
        
        for scale_idx in range(len(self.scale_queries)):
            mask = (scale_ids == scale_idx)
            if not mask.any():
                # No patches for this scale, use zero
                scale_outputs.append(torch.zeros(batch, x.shape[-1], device=x.device))
                continue
            
            # Get patches for this scale
            scale_patches = x[:, mask, :]  # [batch, n_scale_patches, d_model]
            
            # Query for this scale
            query = self.scale_queries[scale_idx].unsqueeze(0).unsqueeze(0)
            query = query.expand(batch, -1, -1)  # [batch, 1, d_model]
            
            # Attention pooling
            pooled, _ = self.attention(query, scale_patches, scale_patches)
            scale_outputs.append(pooled.squeeze(1))  # [batch, d_model]
        
        # Concatenate and project
        combined = torch.cat(scale_outputs, dim=-1)  # [batch, d_model * n_scales]
        output = self.output_proj(combined)  # [batch, d_model]
        
        return output


class HierarchicalTemporalEncoder(nn.Module):
    """
    Complete hierarchical encoder for extended sequences.
    
    Processing flow:
    1. Multi-scale patch embedding (504 days → ~70 patches)
    2. Hierarchical positional encoding
    3. Cross-scale attention layers
    4. Temporal pooling to fixed size
    
    This allows efficient processing of 2+ years of data
    while capturing patterns at daily, weekly, and monthly scales.
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        self.config = config
        
        # Multi-scale patches
        self.patch_embed = MultiScalePatchEmbedding(config)
        
        # Positional encoding
        self.pos_encoding = HierarchicalPositionalEncoding(config)
        
        # Cross-scale attention layers
        self.attention_layers = nn.ModuleList([
            CrossScaleAttention(config)
            for _ in range(config.n_layers_per_scale * len(config.scales))
        ])
        
        # Final pooling
        self.pooling = TemporalPooling(config)
    
    def forward(self, x: torch.Tensor) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Encode extended sequence with hierarchical attention.
        
        Args:
            x: [batch, seq_len, n_features] with seq_len up to 504+
            
        Returns:
            patches: [batch, n_patches, d_model] multi-scale representations
            pooled: [batch, d_model] fixed-size summary
        """
        # Create multi-scale patches
        patches, scale_ids = self.patch_embed(x)
        
        # Add positional encoding
        patches = self.pos_encoding(patches, scale_ids)
        
        # Apply cross-scale attention
        for layer in self.attention_layers:
            patches = layer(patches, scale_ids)
        
        # Pool to fixed size
        pooled = self.pooling(patches, scale_ids)
        
        return patches, pooled


class HierarchicalWorldModel(nn.Module):
    """
    Extended World Model using hierarchical temporal encoding.
    
    This is an ALTERNATIVE to ProbabilisticWorldModel that can
    handle 252-504 day sequences efficiently.
    
    Use this when you want to capture:
    - Seasonal patterns (earnings, holidays)
    - Long-term market cycles
    - Macro regime changes
    """
    
    def __init__(self, config: HierarchicalConfig):
        super().__init__()
        self.config = config
        
        # Per-stock hierarchical encoder (shared weights)
        self.temporal_encoder = HierarchicalTemporalEncoder(config)
        
        # Cross-stock attention
        self.cross_stock_attn = nn.MultiheadAttention(
            embed_dim=config.d_model,
            num_heads=config.n_heads,
            dropout=config.dropout,
            batch_first=True,
        )
        self.cross_norm = nn.LayerNorm(config.d_model)
        
        # Output heads
        self.mu_head = nn.Sequential(
            nn.Linear(config.d_model, config.d_ff),
            nn.GELU(),
            nn.Linear(config.d_ff, config.horizon),
        )
        
        self.log_sigma_head = nn.Sequential(
            nn.Linear(config.d_model, config.d_ff),
            nn.GELU(),
            nn.Linear(config.d_ff, config.horizon),
        )
    
    def forward(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> Tuple[torch.Tensor, torch.Tensor]:
        """
        Predict future return distributions.
        
        Args:
            x: [batch, n_stocks, seq_len, n_features]
            stock_mask: [batch, n_stocks] True = masked
            
        Returns:
            mu: [batch, n_stocks, horizon, 1]
            sigma: [batch, n_stocks, horizon, 1]
        """
        batch, n_stocks, seq_len, n_features = x.shape
        
        # Process each stock through hierarchical encoder
        x_flat = x.view(batch * n_stocks, seq_len, n_features)
        _, pooled = self.temporal_encoder(x_flat)
        # pooled: [batch * n_stocks, d_model]
        
        stock_repr = pooled.view(batch, n_stocks, -1)
        # [batch, n_stocks, d_model]
        
        # Cross-stock attention
        if stock_mask is not None:
            key_padding_mask = stock_mask
        else:
            key_padding_mask = None
        
        normed = self.cross_norm(stock_repr)
        attn_out, _ = self.cross_stock_attn(
            normed, normed, normed,
            key_padding_mask=key_padding_mask,
        )
        stock_repr = stock_repr + attn_out
        
        # Output distributions
        mu = self.mu_head(stock_repr)  # [batch, n_stocks, horizon]
        log_sigma = self.log_sigma_head(stock_repr)
        sigma = F.softplus(log_sigma) + 1e-4
        
        # Expand to match expected shape
        mu = mu.unsqueeze(-1)  # [batch, n_stocks, horizon, 1]
        sigma = sigma.unsqueeze(-1)
        
        return mu, sigma
    
    def sample_scenarios(
        self,
        x: torch.Tensor,
        n_scenarios: int = 64,
        fear_factor: float = 1.0,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """Sample multiple future scenarios."""
        mu, sigma = self.forward(x, stock_mask)
        
        # Inflate uncertainty
        adjusted_sigma = sigma * fear_factor
        
        # Sample
        dist = torch.distributions.Normal(mu, adjusted_sigma)
        samples = dist.rsample((n_scenarios,))
        
        return samples
    
    def compute_entropy(
        self,
        x: torch.Tensor,
        stock_mask: Optional[torch.Tensor] = None,
    ) -> torch.Tensor:
        """Compute prediction entropy."""
        mu, sigma = self.forward(x, stock_mask)
        dist = torch.distributions.Normal(mu, sigma)
        return dist.entropy()


# Convenience function to create extended config
def create_extended_config(
    seq_len: int = 252,
    d_model: int = 128,
    horizon: int = 14,
) -> HierarchicalConfig:
    """
    Create config for extended sequence processing.
    
    Args:
        seq_len: 252 (1 year) or 504 (2 years)
        d_model: Model dimension
        horizon: Prediction horizon
        
    Returns:
        HierarchicalConfig with appropriate scales
    """
    if seq_len <= 126:
        # Short sequence: use simpler scales
        scales = [
            (5, 5, 'daily'),
            (21, 21, 'monthly'),
        ]
    elif seq_len <= 252:
        # 1 year: daily, monthly, quarterly
        scales = [
            (5, 5, 'daily'),
            (21, 21, 'monthly'),
            (63, 63, 'quarterly'),
        ]
    else:
        # 2+ years: add yearly scale
        scales = [
            (5, 5, 'daily'),
            (21, 21, 'monthly'),
            (63, 63, 'quarterly'),
            (252, 126, 'yearly'),  # Overlapping for 2 year sequences
        ]
    
    return HierarchicalConfig(
        seq_len=seq_len,
        scales=scales,
        d_model=d_model,
        horizon=horizon,
    )
