"""CSV adapters. Each adapter validates its columns and fails closed."""

from . import canonical, htx, hyperliquid

__all__ = ["canonical", "htx", "hyperliquid"]
