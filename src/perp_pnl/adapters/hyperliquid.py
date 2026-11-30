"""Hyperliquid fills CSV adapter.

Expected columns: dt,coin,dir,side,px,sz,fee,closedPnl
side: A = sell (ask), B = buy (bid). Timestamps are treated as UTC.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from ..models import Fill, Side
from .canonical import _dec

REQUIRED = ("dt", "coin", "side", "px", "sz", "fee")
SIDE_MAP = {"A": Side.SELL, "B": Side.BUY}


def read_fills(path: str | Path, symbol: str | None = None) -> list[Fill]:
    path = Path(path)
    fills: list[Fill] = []
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = set(reader.fieldnames or ())
        missing = set(REQUIRED) - fields
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for line, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            coin = (row.get("coin") or "").strip()
            if symbol and coin != symbol:
                continue
            try:
                side = SIDE_MAP.get((row.get("side") or "").strip())
                if side is None:
                    raise ValueError(f"unknown side {row.get('side')!r}; expected A or B")
                ts = datetime.strptime(
                    (row.get("dt") or "").strip(), "%Y-%m-%d %H:%M:%S"
                ).replace(tzinfo=timezone.utc)
                fills.append(
                    Fill(
                        ts=ts,
                        symbol=coin,
                        side=side,
                        qty=_dec(row.get("sz")),
                        price=_dec(row.get("px")),
                        fee=_dec(row.get("fee")),
                        trade_id=(row.get("tid") or "").strip() or None,
                        exchange_pnl=_dec(row.get("closedPnl")),
                    )
                )
            except Exception as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc
    if not fills:
        raise ValueError(f"{path}: no fills" + (f" for {symbol}" if symbol else ""))
    return fills
