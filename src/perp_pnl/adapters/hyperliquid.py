"""Hyperliquid fills CSV adapter.

Expected columns: dt,coin,dir,side,px,sz,fee,closedPnl
side: A = sell (ask), B = buy (bid). Timestamps are treated as UTC.
"""

from __future__ import annotations

import csv
import json
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

from ..models import Fill, Funding, Side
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


def read_fills_json(
    path: str | Path, symbol: str | None = None
) -> tuple[list[Fill], dict[str, Decimal]]:
    """Read the raw fills JSON, returning fills and each symbol's start position.

    Also checks that every fill's startPosition equals the position reconstructed
    from the previous fill. A mismatch means the export has a gap.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: expected a non-empty JSON array")

    records: dict[str, list[dict]] = {}
    for index, entry in enumerate(data):
        try:
            coin = str(entry["coin"])
            if symbol and coin != symbol:
                continue
            side = SIDE_MAP.get(str(entry["side"]))
            if side is None:
                raise ValueError(f"unknown side {entry['side']!r}; expected A or B")
            records.setdefault(coin, []).append(
                {
                    "index": index,
                    "coin": coin,
                    "side": side,
                    "qty": Decimal(str(entry["sz"])),
                    "start": Decimal(str(entry["startPosition"])),
                    "px": Decimal(str(entry["px"])),
                    "fee": Decimal(str(entry["fee"])),
                    "pnl": Decimal(str(entry["closedPnl"])),
                    "tid": entry.get("tid"),
                    "ts": datetime.fromtimestamp(
                        int(entry["time"]) / 1000, tz=timezone.utc
                    ),
                }
            )
        except Exception as exc:
            raise ValueError(f"{path}: entry {index}: {exc}") from exc

    starts: dict[str, Decimal] = {}
    fills: list[Fill] = []
    for coin, recs in records.items():
        groups: dict[datetime, list[dict]] = {}
        for rec in recs:
            groups.setdefault(rec["ts"], []).append(rec)

        running: Decimal | None = None
        opening: Decimal | None = None
        ordered: list[dict] = []

        for ts in sorted(groups):
            group = groups[ts]
            if running is None:
                starts_in = {r["start"] for r in group}
                ends_in = {
                    r["start"]
                    + (r["qty"] if r["side"] is Side.BUY else -r["qty"])
                    for r in group
                }
                candidates = starts_in - ends_in
                if len(candidates) != 1:
                    raise ValueError(
                        f"{path}: {coin}: cannot determine opening position at "
                        f"{ts.isoformat()} (candidates {sorted(candidates)})"
                    )
                running = candidates.pop()
                opening = running

            pending = list(group)
            while pending:
                matches = [r for r in pending if r["start"] == running]
                if not matches:
                    raise ValueError(
                        f"{path}: {coin}: no fill starts at position {running} "
                        f"at {ts.isoformat()}; the export has a gap"
                    )
                rec = min(matches, key=lambda r: r["index"])
                pending.remove(rec)
                ordered.append(rec)
                running += rec["qty"] if rec["side"] is Side.BUY else -rec["qty"]

        assert opening is not None
        starts[coin] = opening
        for rec in ordered:
            fills.append(
                Fill(
                    ts=rec["ts"],
                    symbol=coin,
                    side=rec["side"],
                    qty=rec["qty"],
                    price=rec["px"],
                    fee=rec["fee"],
                    trade_id=str(rec["tid"]) if rec["tid"] is not None else None,
                    exchange_pnl=rec["pnl"],
                )
            )

    if not fills:
        raise ValueError(f"{path}: no fills" + (f" for {symbol}" if symbol else ""))
    return fills, starts


def read_funding_json(
    path: str | Path, symbol: str | None = None
) -> list[Funding]:
    """Read Hyperliquid raw funding history (delta.type == 'funding').

    The statement gives usdc, szi and fundingRate but no mark price, so the
    amount is booked as reported and not recomputed from a mark.
    """
    path = Path(path)
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except json.JSONDecodeError as exc:
        raise ValueError(f"{path}: invalid JSON: {exc}") from exc
    if not isinstance(data, list) or not data:
        raise ValueError(f"{path}: expected a non-empty JSON array")

    events: list[Funding] = []
    for index, entry in enumerate(data):
        try:
            delta = entry.get("delta") or {}
            if delta.get("type") != "funding":
                continue
            coin = str(delta["coin"])
            if symbol and coin != symbol:
                continue
            usdc = Decimal(str(delta["usdc"]))
            events.append(
                Funding(
                    ts=datetime.fromtimestamp(
                        int(entry["time"]) / 1000, tz=timezone.utc
                    ),
                    symbol=coin,
                    amount=usdc,
                    rate=Decimal(str(delta["fundingRate"])),
                    position_qty=Decimal(str(delta["szi"])),
                    reported_amount=usdc,
                    event_id=f"{entry['time']}-{coin}-{index}",
                    samples=(
                        int(delta["nSamples"])
                        if delta.get("nSamples") is not None
                        else None
                    ),
                )
            )
        except Exception as exc:
            raise ValueError(f"{path}: entry {index}: {exc}") from exc

    if not events:
        raise ValueError(f"{path}: no funding events" + (f" for {symbol}" if symbol else ""))
    events.sort(key=lambda event: event.ts)
    return events
