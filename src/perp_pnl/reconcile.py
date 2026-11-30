"""Compare computed ledger output with exchange-provided statement fields."""

from __future__ import annotations

from dataclasses import dataclass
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
    def ok(self) -> bool:
        if self.breaks:
            return False
        if self.fills and self.compared_fills == self.fills:
            delta = self.realized_delta
            if delta is not None and abs(delta) > self.tolerance:
                return False
        return True


def reconcile(
    ledger: Ledger,
    tolerance: Decimal = Decimal("0.000001"),
    symbol: str | None = None,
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

    funding_by_symbol: dict[str, Decimal] = {}
    for event in ledger.funding_events:
        if symbol and event.symbol != symbol:
            continue
        funding_by_symbol[event.symbol] = (
            funding_by_symbol.get(event.symbol, Decimal("0")) + event.amount
        )

    summaries: list[SymbolSummary] = []
    for sym, results in sorted(by_symbol.items()):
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
                funding=funding_by_symbol.get(sym, Decimal("0")),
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
