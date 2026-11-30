"""Core value objects for perp-pnl.

Sign conventions
----------------
- Fill.qty is always positive; Fill.side decides direction.
- A positive Position.qty is long, negative is short.
- realized and funding are quote-currency amounts.
- funding is positive when credited to the account.
- Fees are positive costs and are subtracted from net PnL.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime
from decimal import Decimal
from enum import Enum


class Side(str, Enum):
    BUY = "buy"
    SELL = "sell"

    @classmethod
    def parse(cls, value: str) -> "Side":
        v = value.strip().lower()
        if v in {"buy", "b"}:
            return cls.BUY
        if v in {"sell", "s"}:
            return cls.SELL
        raise ValueError(f"unknown side {value!r}; expected buy/sell")


@dataclass(frozen=True, slots=True)
class Fill:
    ts: datetime
    symbol: str
    side: Side
    qty: Decimal
    price: Decimal
    fee: Decimal = Decimal("0")
    trade_id: str | None = None
    exchange_pnl: Decimal | None = None
    raw: dict[str, str] = field(default_factory=dict, compare=False, repr=False)

    def __post_init__(self) -> None:
        if self.ts.tzinfo is None:
            raise ValueError("Fill.ts must be timezone-aware")
        if not self.symbol:
            raise ValueError("Fill.symbol is required")
        if not isinstance(self.side, Side):
            object.__setattr__(self, "side", Side.parse(str(self.side)))
        if self.qty <= 0:
            raise ValueError("Fill.qty must be positive")
        if self.price <= 0:
            raise ValueError("Fill.price must be positive")
        if self.fee < 0:
            raise ValueError("Fill.fee must be non-negative")

    @property
    def signed_qty(self) -> Decimal:
        return self.qty if self.side is Side.BUY else -self.qty


@dataclass(frozen=True, slots=True)
class OpeningPosition:
    """Position held before the first fill in a statement window."""

    symbol: str
    qty: Decimal
    avg_entry: Decimal

    def __post_init__(self) -> None:
        if not self.symbol:
            raise ValueError("OpeningPosition.symbol is required")
        if self.qty == 0:
            raise ValueError("OpeningPosition.qty must be non-zero")
        if self.avg_entry <= 0:
            raise ValueError("OpeningPosition.avg_entry must be positive")


@dataclass(frozen=True, slots=True)
class Funding:
    ts: datetime
    symbol: str
    amount: Decimal
    rate: Decimal | None = None
    position_qty: Decimal | None = None
    mark_price: Decimal | None = None
    reported_amount: Decimal | None = None
    event_id: str | None = None
    samples: int | None = None

    def __post_init__(self) -> None:
        if self.ts.tzinfo is None:
            raise ValueError("Funding.ts must be timezone-aware")
        if not self.symbol:
            raise ValueError("Funding.symbol is required")

    @property
    def computed(self) -> Decimal | None:
        """Rate-derived amount, when the statement provides a mark price."""
        if self.rate is None or self.position_qty is None or self.mark_price is None:
            return None
        return -(self.position_qty * self.mark_price * self.rate)

    @property
    def reported(self) -> Decimal:
        """Statement amount; falls back to the booked amount."""
        return self.amount if self.reported_amount is None else self.reported_amount


@dataclass(frozen=True, slots=True)
class FundingRate:
    ts: datetime
    symbol: str
    rate: Decimal

    def __post_init__(self) -> None:
        if self.ts.tzinfo is None:
            raise ValueError("FundingRate.ts must be timezone-aware")


@dataclass(slots=True)
class Position:
    symbol: str
    qty: Decimal = Decimal("0")
    avg_entry: Decimal = Decimal("0")
    realized: Decimal = Decimal("0")
    fees: Decimal = Decimal("0")
    funding: Decimal = Decimal("0")

    @property
    def net(self) -> Decimal:
        """Realized minus fees plus funding, in quote currency."""
        return self.realized - self.fees + self.funding
