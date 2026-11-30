"""HTX funding-rate CSV adapter.

Expected columns: ts (epoch milliseconds), funding_rate.
The file has no symbol column; pass one explicitly.
"""

from __future__ import annotations

import csv
from datetime import datetime, timezone
from pathlib import Path

from ..models import FundingRate
from .canonical import _dec

REQUIRED = ("ts", "funding_rate")


def read_funding_rates(path: str | Path, symbol: str) -> list[FundingRate]:
    path = Path(path)
    rates: list[FundingRate] = []
    last_ts: datetime | None = None
    with path.open(newline="", encoding="utf-8-sig") as fh:
        reader = csv.DictReader(fh)
        fields = set(reader.fieldnames or ())
        missing = set(REQUIRED) - fields
        if missing:
            raise ValueError(f"{path}: missing columns {sorted(missing)}")
        for line, row in enumerate(reader, start=2):
            if not any((v or "").strip() for v in row.values()):
                continue
            try:
                ts = datetime.fromtimestamp(
                    int((row.get("ts") or "").strip()) / 1000, tz=timezone.utc
                )
                rate = _dec(row.get("funding_rate"))
            except Exception as exc:
                raise ValueError(f"{path}:{line}: {exc}") from exc
            if last_ts is not None and ts <= last_ts:
                raise ValueError(
                    f"{path}:{line}: timestamps must be strictly increasing "
                    f"({ts.isoformat()} after {last_ts.isoformat()})"
                )
            last_ts = ts
            rates.append(FundingRate(ts=ts, symbol=symbol, rate=rate))
    if not rates:
        raise ValueError(f"{path}: no funding rates")
    return rates
