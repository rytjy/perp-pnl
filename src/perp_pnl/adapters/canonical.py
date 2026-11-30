"""Canonical CSV adapter.

fills CSV:    ts,symbol,side,qty,price[,fee,trade_id,exchange_pnl]
funding CSV:  ts,symbol,amount[,rate,position_qty,mark_price]
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from decimal import Decimal, InvalidOperation
from pathlib import Path

from ..models import Fill, Funding, OpeningPosition, Side

FILL_REQUIRED = ("ts", "symbol", "side", "qty", "price")
FUNDING_REQUIRED = ("ts", "symbol", "amount")


def _ts(value: str) -> datetime:
    text = value.strip().replace("Z", "+00:00")
    dt = datetime.fromisoformat(text)
    if dt.tzinfo is None:
        dt = dt.replace(tzinfo=timezone.utc)
    return dt


def _dec(value: str | None, default: str = "0") -> Decimal:
    text = (value or "").strip() or default
    try:
        return Decimal(text)
    except InvalidOperation as exc:
        raise ValueError(f"not a decimal: {value!r}") from exc


def _rows(path: str | Path, required: tuple[str, ...]):
    path = Path(path)
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = set(reader.fieldnames or ())
        missing = set(required) - fields
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for line, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            try:
                yield line, row
            except Exception as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc


def read_fills(path: str | Path) -> list[Fill]:
    fills: list[Fill] = []
    for line, row in _rows(path, FILL_REQUIRED):
        try:
            pnl_text = (row.get("exchange_pnl") or "").strip()
            fills.append(
                Fill(
                    ts=_ts(row["ts"]),
                    symbol=row["symbol"].strip(),
                    side=Side.parse(row["side"]),
                    qty=_dec(row["qty"]),
                    price=_dec(row["price"]),
                    fee=_dec(row.get("fee")),
                    trade_id=(row.get("trade_id") or "").strip() or None,
                    exchange_pnl=_dec(pnl_text) if pnl_text else None,
                )
            )
        except Exception as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
    if not fills:
        raise ValueError(f"{path}: no fills")
    return fills


def read_funding(path: str | Path) -> list[Funding]:
    events: list[Funding] = []
    for line, row in _rows(path, FUNDING_REQUIRED):
        try:
            events.append(
                Funding(
                    ts=_ts(row["ts"]),
                    symbol=row["symbol"].strip(),
                    amount=_dec(row["amount"]),
                    rate=_dec(row["rate"]) if (row.get("rate") or "").strip() else None,
                    position_qty=(
                        _dec(row["position_qty"])
                        if (row.get("position_qty") or "").strip()
                        else None
                    ),
                    mark_price=(
                        _dec(row["mark_price"])
                        if (row.get("mark_price") or "").strip()
                        else None
                    ),
                )
            )
        except Exception as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
    if not events:
        raise ValueError(f"{path}: no funding events")
    return events


def read_openings(path: str | Path) -> dict[str, OpeningPosition]:
    """Read opening positions: symbol,qty,avg_entry."""
    openings: dict[str, OpeningPosition] = {}
    for line, row in _rows(path, ("symbol", "qty", "avg_entry")):
        try:
            symbol = row["symbol"].strip()
            opening = OpeningPosition(
                symbol=symbol,
                qty=_dec(row["qty"]),
                avg_entry=_dec(row["avg_entry"]),
            )
        except Exception as exc:
            raise ValueError(f"{path}:{line}: {exc}") from exc
        if symbol in openings:
            raise ValueError(f"{path}:{line}: duplicate opening for {symbol}")
        openings[symbol] = opening
    if not openings:
        raise ValueError(f"{path}: no opening positions")
    return openings
