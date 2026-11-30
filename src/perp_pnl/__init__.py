"""perp-pnl: independent perpetual-futures PnL reconciliation."""

from .engine import DuplicateFillError, FillResult, Ledger, apply_fill, funding_amount
from .models import Fill, Funding, FundingRate, OpeningPosition, Position, Side
from .reconcile import Break, SymbolSummary, reconcile

__all__ = [
    "Break",
    "DuplicateFillError",
    "Fill",
    "FillResult",
    "Funding",
    "FundingRate",
    "Ledger",
    "OpeningPosition",
    "Position",
    "Side",
    "SymbolSummary",
    "apply_fill",
    "funding_amount",
    "reconcile",
]

__version__ = "0.0.1"
