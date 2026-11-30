"""Position accounting and funding accrual."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from decimal import ROUND_DOWN, Decimal

from .models import Fill, Funding, OpeningPosition, Position, Side


class DuplicateFillError(ValueError):
    """Raised when the same (symbol, trade_id) appears twice."""


@dataclass(frozen=True, slots=True)
class FillResult:
    fill: Fill
    realized: Decimal
    fee: Decimal
    position_after: Decimal
    avg_entry_after: Decimal


def _sign(value: Decimal) -> int:
    if value > 0:
        return 1
    if value < 0:
        return -1
    return 0


def _truncate(value: Decimal, quantum: Decimal | None) -> Decimal:
    """Apply an exchange's stored average-entry precision (truncation)."""
    if quantum is None or quantum <= 0:
        return value
    return (value / quantum).to_integral_value(rounding=ROUND_DOWN) * quantum


def apply_fill(
    position: Position,
    fill: Fill,
    avg_entry_quantum: Decimal | None = None,
) -> FillResult:
    """Apply one fill in place using average-cost accounting.

    A fill that crosses zero closes the old position and opens the remainder at
    the fill price. Returns gross realized PnL for this fill (before fees).
    """
    if fill.symbol != position.symbol:
        raise ValueError(f"fill symbol {fill.symbol!r} != position {position.symbol!r}")
    if fill.qty <= 0:
        raise ValueError("fill qty must be positive")

    delta = fill.qty if fill.side is Side.BUY else -fill.qty
    realized = Decimal("0")

    if position.qty == 0:
        position.qty = delta
        position.avg_entry = fill.price
    elif _sign(position.qty) == _sign(delta):
        old_abs = abs(position.qty)
        add_abs = abs(delta)
        position.avg_entry = _truncate(
            (old_abs * position.avg_entry + add_abs * fill.price)
            / (old_abs + add_abs),
            avg_entry_quantum,
        )
        position.qty += delta
    else:
        closed = min(abs(position.qty), abs(delta))
        realized = (fill.price - position.avg_entry) * closed * _sign(position.qty)
        position.realized += realized
        new_qty = position.qty + delta
        if new_qty == 0:
            position.avg_entry = Decimal("0")
        elif _sign(new_qty) != _sign(position.qty):
            position.avg_entry = fill.price
        position.qty = new_qty

    position.fees += fill.fee
    return FillResult(
        fill=fill,
        realized=realized,
        fee=fill.fee,
        position_after=position.qty,
        avg_entry_after=position.avg_entry,
    )


def apply_funding(position: Position, funding: Funding) -> Decimal:
    if funding.symbol != position.symbol:
        raise ValueError(
            f"funding symbol {funding.symbol!r} != position {position.symbol!r}"
        )
    position.funding += funding.amount
    return funding.amount


def funding_amount(position_qty: Decimal, mark_price: Decimal, rate: Decimal) -> Decimal:
    """Funding cash flow for a held position.

    Positive rate means longs pay. position_qty > 0 is long.
    """
    return -(position_qty * mark_price * rate)


class Ledger:
    """Ordered application of fills and funding events."""

    def __init__(
        self,
        openings: Iterable[OpeningPosition] = (),
        avg_entry_quantum: Decimal | None = None,
    ) -> None:
        self.positions: dict[str, Position] = {}
        self.initial: dict[str, tuple[Decimal, Decimal]] = {}
        self.results: list[FillResult] = []
        self.funding_events: list[Funding] = []
        self._seen: set[tuple[str, str]] = set()
        self.avg_entry_quantum = avg_entry_quantum
        for opening in openings:
            self.open_position(opening)

    def position(self, symbol: str) -> Position:
        return self.positions.setdefault(symbol, Position(symbol))

    def open_position(self, opening: OpeningPosition) -> Position:
        if opening.symbol in self.positions:
            raise ValueError(f"position {opening.symbol} already exists")
        position = Position(
            symbol=opening.symbol, qty=opening.qty, avg_entry=opening.avg_entry
        )
        self.positions[opening.symbol] = position
        self.initial[opening.symbol] = (opening.qty, opening.avg_entry)
        return position

    def apply(self, fill: Fill) -> FillResult:
        if fill.symbol not in self.initial:
            position = self.position(fill.symbol)
            self.initial[fill.symbol] = (position.qty, position.avg_entry)
        if fill.trade_id:
            key = (fill.symbol, fill.trade_id)
            if key in self._seen:
                raise DuplicateFillError(
                    f"duplicate fill {fill.symbol} trade_id={fill.trade_id}"
                )
            self._seen.add(key)
        result = apply_fill(
            self.position(fill.symbol), fill, self.avg_entry_quantum
        )
        self.results.append(result)
        return result

    def apply_many(
        self, fills: list[Fill], sort_by_time: bool = True
    ) -> list[FillResult]:
        ordered = sorted(fills, key=lambda f: f.ts) if sort_by_time else list(fills)
        return [self.apply(f) for f in ordered]

    def apply_funding(self, funding: Funding) -> Decimal:
        self.funding_events.append(funding)
        return apply_funding(self.position(funding.symbol), funding)

    def realized(self, symbol: str) -> Decimal:
        return self.position(symbol).realized
