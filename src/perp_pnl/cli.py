"""Command line entry points."""

from __future__ import annotations

import argparse
import json
import sys
from decimal import Decimal, InvalidOperation

from .adapters import canonical, htx, hyperliquid
from .engine import Ledger, funding_amount
from .reconcile import format_markdown, reconcile


def _decimal(value: str) -> Decimal:
    try:
        return Decimal(value)
    except InvalidOperation as exc:
        raise argparse.ArgumentTypeError(f"not a decimal: {value!r}") from exc


def _build_ledger(args: argparse.Namespace) -> Ledger:
    starts: dict[str, Decimal] = {}
    if args.format == "hyperliquid":
        fills = hyperliquid.read_fills(args.fills, symbol=args.symbol)
    elif args.format == "hyperliquid-json":
        fills, starts = hyperliquid.read_fills_json(args.fills, symbol=args.symbol)
    elif args.format == "canonical":
        fills = canonical.read_fills(args.fills)
        if args.symbol:
            fills = [f for f in fills if f.symbol == args.symbol]
    else:
        raise SystemExit(f"unknown format {args.format}")

    if not fills:
        suffix = f" for {args.symbol}" if args.symbol else ""
        raise SystemExit(f"no fills in {args.fills}{suffix}")

    openings = canonical.read_openings(args.openings) if args.openings else {}
    missing: list[str] = []
    for sym, qty in sorted(starts.items()):
        if qty == 0:
            continue
        opening = openings.get(sym)
        if opening is None:
            missing.append(f"{sym} start_qty={qty}")
        elif opening.qty != qty:
            raise SystemExit(
                f"opening qty mismatch for {sym}: "
                f"statement={qty} openings={opening.qty}"
            )
    if missing:
        raise SystemExit(
            "opening basis required for: "
            + ", ".join(missing)
            + "; pass --openings symbol,qty,avg_entry"
        )

    ledger = Ledger(
        openings=openings.values(), avg_entry_quantum=args.avg_entry_quantum
    )
    ledger.apply_many(fills, sort_by_time=args.format != "hyperliquid-json")
    if args.funding:
        if args.funding_format == "hyperliquid-json":
            funding_events = hyperliquid.read_funding_json(
                args.funding, symbol=args.symbol
            )
        else:
            funding_events = canonical.read_funding(args.funding)
        for event in funding_events:
            if args.symbol and event.symbol != args.symbol:
                continue
            ledger.apply_funding(event)
    return ledger


def _summary_json(summary) -> dict:
    return {
        "symbol": summary.symbol,
        "opening_qty": str(summary.opening_qty),
        "opening_avg_entry": str(summary.opening_avg_entry),
        "fills": summary.fills,
        "compared": summary.compared_fills,
        "computed_realized": str(summary.computed_realized),
        "reported_realized": (
            None if summary.reported_realized is None else str(summary.reported_realized)
        ),
        "delta": (
            None if summary.realized_delta is None else str(summary.realized_delta)
        ),
        "fees": str(summary.computed_fees),
        "funding": str(summary.funding),
        "funding_events": summary.funding_events,
        "funding_computed": (
            None
            if summary.funding_computed is None
            else str(summary.funding_computed)
        ),
        "funding_reported": str(summary.funding_reported),
        "funding_delta": (
            None if summary.funding_delta is None else str(summary.funding_delta)
        ),
        "funding_position_checked": summary.funding_position_checked,
        "funding_position_range_checked": summary.funding_position_range_checked,
        "funding_position_skipped": summary.funding_position_skipped,
        "funding_breaks": [
            {
                "ts": b.ts,
                "kind": b.kind,
                "computed": None if b.computed is None else str(b.computed),
                "reported": str(b.reported),
                "delta": str(b.delta),
            }
            for b in summary.funding_breaks
        ],
        "ok": summary.ok,
        "breaks": [
            {
                "ts": b.fill_ts,
                "side": b.side,
                "qty": str(b.qty),
                "price": str(b.price),
                "computed": str(b.computed),
                "reported": str(b.reported),
                "delta": str(b.delta),
            }
            for b in summary.breaks
        ],
    }


def _parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="perp-pnl",
        description="Reconcile perpetual-futures PnL, fees and funding.",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    rec = sub.add_parser("reconcile", help="reconcile fills against a statement")
    rec.add_argument(
        "--format",
        choices=("hyperliquid", "hyperliquid-json", "canonical"),
        default="hyperliquid",
    )
    rec.add_argument("--fills", required=True, help="fills CSV or JSON path")
    rec.add_argument(
        "--openings",
        help="opening positions CSV: symbol,qty,avg_entry",
    )
    rec.add_argument("--funding", help="funding statement path")
    rec.add_argument(
        "--funding-format",
        choices=("canonical", "hyperliquid-json"),
        default="canonical",
    )
    rec.add_argument("--symbol", help="limit to one symbol")
    rec.add_argument("--tol", type=_decimal, default=Decimal("0.01"))
    rec.add_argument(
        "--avg-entry-quantum",
        type=_decimal,
        default=None,
        help="truncate average entry to this step, if the exchange stores it that way",
    )
    rec.add_argument("--json", action="store_true")
    rec.add_argument("--show-breaks", type=int, default=10)

    fund = sub.add_parser("funding", help="check a funding-rate series")
    fund.add_argument("--format", choices=("htx",), default="htx")
    fund.add_argument("--file", required=True)
    fund.add_argument("--symbol", required=True)
    fund.add_argument("--position-qty", required=True)
    fund.add_argument("--mark-price", required=True)
    fund.add_argument("--json", action="store_true")
    return parser


def main(argv: list[str] | None = None) -> int:
    args = _parser().parse_args(argv)

    if args.command == "reconcile":
        ledger = _build_ledger(args)
        summaries = reconcile(ledger, tolerance=args.tol, symbol=args.symbol)
        if not summaries:
            print("no fills to reconcile", file=sys.stderr)
            return 2
        ok = all(s.ok for s in summaries)
        if args.json:
            print(
                json.dumps(
                    {
                        "tolerance": str(args.tol),
                        "ok": ok,
                        "symbols": [_summary_json(s) for s in summaries],
                    },
                    indent=2,
                )
            )
        else:
            print(format_markdown(summaries, args.tol, show_breaks=args.show_breaks))
        return 0 if ok else 1

    if args.command == "funding":
        rates = htx.read_funding_rates(args.file, args.symbol)
        qty = Decimal(args.position_qty)
        mark = Decimal(args.mark_price)
        total = sum((funding_amount(qty, mark, r.rate) for r in rates), Decimal("0"))
        mean = sum((r.rate for r in rates), Decimal("0")) / len(rates)
        payload = {
            "symbol": args.symbol,
            "intervals": len(rates),
            "first": rates[0].ts.isoformat(),
            "last": rates[-1].ts.isoformat(),
            "rate_min": str(min(r.rate for r in rates)),
            "rate_max": str(max(r.rate for r in rates)),
            "rate_mean": str(mean),
            "position_qty": str(qty),
            "mark_price": str(mark),
            "total_funding_constant_position": str(total),
            "assumption": "constant position and mark price across all intervals",
        }
        if args.json:
            print(json.dumps(payload, indent=2))
        else:
            print("# perp-pnl funding check")
            print()
            for key, value in payload.items():
                print(f"{key}: {value}")
        return 0

    return 2
