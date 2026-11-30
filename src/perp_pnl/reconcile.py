"""Compare computed ledger output with exchange-provided statement fields."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import timedelta
from decimal import Decimal

from .engine import FillResult, Ledger


@dataclass(frozen=True, slots=True)
class Break:
    fill_ts: str
    symbol: str
    side: str
    qty: Decimal
    price: Decimal
    computed: Decimal
    reported: Decimal
    delta: Decimal


@dataclass(frozen=True, slots=True)
class FundingBreak:
    ts: str
    symbol: str
    kind: str  # "amount" or "position"
    computed: Decimal | None
    reported: Decimal
    delta: Decimal


@dataclass(frozen=True, slots=True)
class SymbolSummary:
    symbol: str
    opening_qty: Decimal
    opening_avg_entry: Decimal
    fills: int
    compared_fills: int
    computed_realized: Decimal
    reported_realized: Decimal | None
    computed_fees: Decimal
    funding: Decimal
    funding_events: int
    funding_computed: Decimal | None
    funding_reported: Decimal
    funding_position_checked: int
    funding_position_range_checked: int
    funding_position_skipped: int
    funding_breaks: tuple[FundingBreak, ...]
    breaks: tuple[Break, ...]
    tolerance: Decimal

    @property
    def trade_net_computed(self) -> Decimal:
        return self.computed_realized - self.computed_fees

    @property
    def trade_net_reported(self) -> Decimal | None:
        if self.reported_realized is None:
            return None
        return self.reported_realized - self.computed_fees

    @property
    def realized_delta(self) -> Decimal | None:
        if self.reported_realized is None:
            return None
        return self.computed_realized - self.reported_realized

    @property
    def funding_delta(self) -> Decimal | None:
        if self.funding_computed is None:
            return None
        return self.funding_computed - self.funding_reported

    @property
    def ok(self) -> bool:
        if self.breaks or self.funding_breaks:
            return False
        if self.fills and self.compared_fills == self.fills:
            delta = self.realized_delta
            if delta is not None and abs(delta) > self.tolerance:
                return False
        return True


# Aggregated funding rows (nSamples set) report the mean position over samples
# taken inside one funding day; individual sample times are not published. An
# exact instant check is impossible, so those rows get a necessary-condition
# check: the reported mean must sit inside the day's position range.
FUNDING_DAY = timedelta(days=1)


def _position_at(ledger: Ledger, symbol: str, ts) -> Decimal:
    qty, _ = ledger.initial.get(symbol, (Decimal("0"), Decimal("0")))
    for result in ledger.results:
        if result.fill.symbol == symbol and result.fill.ts <= ts:
            qty += result.fill.signed_qty
    return qty


def _position_range(ledger: Ledger, symbol: str, start, end) -> tuple[Decimal, Decimal] | None:
    """Min/max position held over [start, end), or None without position history."""
    qty, _ = ledger.initial.get(symbol, (Decimal("0"), Decimal("0")))
    seen_before = qty != 0
    positions: list[Decimal] = []
    started = False
    ordered = sorted(
        (r for r in ledger.results if r.fill.symbol == symbol),
        key=lambda r: r.fill.ts,
    )
    for result in ordered:
        ts = result.fill.ts
        if ts <= start:
            qty += result.fill.signed_qty
            seen_before = True
        elif ts < end:
            if not started:
                positions.append(qty)
                started = True
            qty += result.fill.signed_qty
            positions.append(qty)
    if not seen_before and not positions:
        return None
    if not positions:
        return qty, qty
    return min(positions), max(positions)


def reconcile(
    ledger: Ledger,
    tolerance: Decimal = Decimal("0.000001"),
    symbol: str | None = None,
    position_tolerance: Decimal = Decimal("0.00000001"),
) -> list[SymbolSummary]:
    """Build one summary per symbol.

    Aggregate comparison is only claimed when every fill for that symbol carries
    an exchange_pnl. Partial statements still get per-fill break checks.
    """
    by_symbol: dict[str, list[FillResult]] = {}
    for result in ledger.results:
        if symbol and result.fill.symbol != symbol:
            continue
        by_symbol.setdefault(result.fill.symbol, []).append(result)

    funding_by_symbol: dict[str, list] = {}
    for event in ledger.funding_events:
        if symbol and event.symbol != symbol:
            continue
        funding_by_symbol.setdefault(event.symbol, []).append(event)

    summaries: list[SymbolSummary] = []
    for sym in sorted(set(by_symbol) | set(funding_by_symbol)):
        results = by_symbol.get(sym, [])
        computed_realized = sum((r.realized for r in results), Decimal("0"))
        fees = sum((r.fill.fee for r in results), Decimal("0"))
        compared = [r for r in results if r.fill.exchange_pnl is not None]

        reported: Decimal | None = None
        if compared and len(compared) == len(results):
            reported = sum(
                (r.fill.exchange_pnl for r in compared if r.fill.exchange_pnl is not None),
                Decimal("0"),
            )

        breaks: list[Break] = []
        for r in compared:
            assert r.fill.exchange_pnl is not None
            delta = r.realized - r.fill.exchange_pnl
            if abs(delta) > tolerance:
                breaks.append(
                    Break(
                        fill_ts=r.fill.ts.isoformat(),
                        symbol=r.fill.symbol,
                        side=r.fill.side.value,
                        qty=r.fill.qty,
                        price=r.fill.price,
                        computed=r.realized,
                        reported=r.fill.exchange_pnl,
                        delta=delta,
                    )
                )
        breaks.sort(key=lambda b: abs(b.delta), reverse=True)

        opening_qty, opening_avg = ledger.initial.get(
            sym, (Decimal("0"), Decimal("0"))
        )
        events = funding_by_symbol.get(sym, [])
        booked = sum((e.amount for e in events), Decimal("0"))
        funding_computed = (
            sum((e.computed for e in events), Decimal("0"))
            if events and all(e.computed is not None for e in events)
            else None
        )
        funding_reported = sum((e.reported for e in events), Decimal("0"))
        funding_breaks: list[FundingBreak] = []
        position_checked = 0
        position_range_checked = 0
        position_skipped = 0
        for event in events:
            if event.position_qty is not None:
                if event.samples is not None:
                    bounds = _position_range(
                        ledger, sym, event.ts, event.ts + FUNDING_DAY
                    )
                    if bounds is None:
                        position_skipped += 1
                    else:
                        position_range_checked += 1
                        low, high = bounds
                        qty = event.position_qty
                        if qty < low or qty > high:
                            bound = low if qty < low else high
                            funding_breaks.append(
                                FundingBreak(
                                    ts=event.ts.isoformat(),
                                    symbol=sym,
                                    kind="position_range",
                                    computed=bound,
                                    reported=qty,
                                    delta=qty - bound,
                                )
                            )
                else:
                    position_checked += 1
                    ledger_pos = _position_at(ledger, sym, event.ts)
                    delta = ledger_pos - event.position_qty
                    if abs(delta) > position_tolerance:
                        funding_breaks.append(
                            FundingBreak(
                                ts=event.ts.isoformat(),
                                symbol=sym,
                                kind="position",
                                computed=ledger_pos,
                                reported=event.position_qty,
                                delta=delta,
                            )
                        )
            if event.computed is not None:
                delta = event.computed - event.reported
                if abs(delta) > tolerance:
                    funding_breaks.append(
                        FundingBreak(
                            ts=event.ts.isoformat(),
                            symbol=sym,
                            kind="amount",
                            computed=event.computed,
                            reported=event.reported,
                            delta=delta,
                        )
                    )
        funding_breaks.sort(key=lambda b: abs(b.delta), reverse=True)
        summaries.append(
            SymbolSummary(
                symbol=sym,
                opening_qty=opening_qty,
                opening_avg_entry=opening_avg,
                fills=len(results),
                compared_fills=len(compared),
                computed_realized=computed_realized,
                reported_realized=reported,
                computed_fees=fees,
                funding=booked,
                funding_events=len(events),
                funding_computed=funding_computed,
                funding_reported=funding_reported,
                funding_position_checked=position_checked,
                funding_position_range_checked=position_range_checked,
                funding_position_skipped=position_skipped,
                funding_breaks=tuple(funding_breaks),
                breaks=tuple(breaks),
                tolerance=tolerance,
            )
        )
    return summaries


def _fmt(value: Decimal | None) -> str:
    if value is None:
        return "-"
    quantized = value.quantize(Decimal("0.00000001"))
    text = format(quantized, "f").rstrip("0").rstrip(".")
    return text or "0"


def format_markdown(
    summaries: list[SymbolSummary], tolerance: Decimal, show_breaks: int = 10
) -> str:
    lines = [
        "# perp-pnl reconciliation",
        "",
        f"tolerance: {_fmt(tolerance)}",
        "",
        "| symbol | fills | compared | realized | statement closedPnl | delta | fees | funding | breaks |",
        "|---|---:|---:|---:|---:|---:|---:|---:|---:|",
    ]
    for s in summaries:
        lines.append(
            f"| {s.symbol} | {s.fills} | {s.compared_fills} | {_fmt(s.computed_realized)} | "
            f"{_fmt(s.reported_realized)} | {_fmt(s.realized_delta)} | {_fmt(s.computed_fees)} | "
            f"{_fmt(s.funding)} | {len(s.breaks)} |"
        )
    lines.append("")
    lines.append(f"result: {'OK' if all(s.ok for s in summaries) else 'BREAKS'}")
    opened = [s for s in summaries if s.opening_qty != 0]
    if opened:
        basis = "; ".join(
            f"{s.symbol} {_fmt(s.opening_qty)} @ {_fmt(s.opening_avg_entry)}"
            for s in opened
        )
        lines.append(f"opening basis: {basis}")
    if any(s.funding_events for s in summaries):
        lines.extend(
            [
                "",
                "## funding",
                "",
                "| symbol | events | booked | computed | statement | delta | exact | range | skipped | breaks |",
                "|---|---:|---:|---:|---:|---:|---:|---:|---:|---:|",
            ]
        )
        for s in summaries:
            if not s.funding_events:
                continue
            lines.append(
                f"| {s.symbol} | {s.funding_events} | {_fmt(s.funding)} | "
                f"{_fmt(s.funding_computed)} | {_fmt(s.funding_reported)} | "
                f"{_fmt(s.funding_delta)} | {s.funding_position_checked} | "
                f"{s.funding_position_range_checked} | {s.funding_position_skipped} | "
                f"{len(s.funding_breaks)} |"
            )
        funding_breaks = [b for s in summaries for b in s.funding_breaks]
        if funding_breaks and show_breaks:
            lines.extend(
                [
                    "",
                    f"### funding breaks (top {min(show_breaks, len(funding_breaks))})",
                    "",
                    "| ts | symbol | kind | ledger/computed | statement | delta |",
                    "|---|---|---|---:|---:|---:|",
                ]
            )
            for b in funding_breaks[:show_breaks]:
                lines.append(
                    f"| {b.ts} | {b.symbol} | {b.kind} | {_fmt(b.computed)} | "
                    f"{_fmt(b.reported)} | {_fmt(b.delta)} |"
                )
    if any(s.compared_fills and s.compared_fills < s.fills for s in summaries):
        lines.append("")
        lines.append("note: partial statement; aggregate comparison skipped for those symbols.")
    for s in summaries:
        if s.breaks and show_breaks:
            lines.extend(
                [
                    "",
                    f"## {s.symbol} breaks (top {min(show_breaks, len(s.breaks))})",
                    "",
                    "| ts | side | qty | price | computed | reported | delta |",
                    "|---|---|---:|---:|---:|---:|---:|",
                ]
            )
            for b in s.breaks[:show_breaks]:
                lines.append(
                    f"| {b.fill_ts} | {b.side} | {_fmt(b.qty)} | {_fmt(b.price)} | "
                    f"{_fmt(b.computed)} | {_fmt(b.reported)} | {_fmt(b.delta)} |"
                )
    return "\n".join(lines)
