import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perp_pnl.adapters import hyperliquid
from perp_pnl.engine import DuplicateFillError, Ledger, apply_fill, funding_amount
from perp_pnl.models import Fill, Funding, OpeningPosition, Position, Side
from perp_pnl.reconcile import reconcile


def utc(day: int = 1, hour: int = 0) -> datetime:
    return datetime(2026, 6, day, hour, tzinfo=timezone.utc)


def fill(side, qty, price, fee="0", tid=None, pnl=None, t=None):
    return Fill(
        t or utc(),
        "BTC",
        Side.parse(side),
        D(qty),
        D(price),
        D(fee),
        tid,
        None if pnl is None else D(pnl),
    )


class EngineTest(unittest.TestCase):
    def test_open_and_close_long(self):
        pos = Position("BTC")
        apply_fill(pos, fill("buy", "1", "100"))
        result = apply_fill(pos, fill("sell", "0.4", "110"))
        self.assertEqual(result.realized, D("4"))
        self.assertEqual(pos.qty, D("0.6"))
        self.assertEqual(pos.avg_entry, D("100"))

    def test_weighted_average(self):
        pos = Position("BTC")
        apply_fill(pos, fill("buy", "1", "100"))
        apply_fill(pos, fill("buy", "1", "120"))
        self.assertEqual(pos.avg_entry, D("110"))
        result = apply_fill(pos, fill("sell", "1", "130"))
        self.assertEqual(result.realized, D("20"))
        self.assertEqual(pos.qty, D("1"))
        self.assertEqual(pos.avg_entry, D("110"))

    def test_flip_long_to_short(self):
        pos = Position("BTC")
        apply_fill(pos, fill("buy", "1", "100"))
        result = apply_fill(pos, fill("sell", "1.5", "110"))
        self.assertEqual(result.realized, D("10"))
        self.assertEqual(pos.qty, D("-0.5"))
        self.assertEqual(pos.avg_entry, D("110"))

    def test_short_profit(self):
        pos = Position("BTC")
        apply_fill(pos, fill("sell", "1", "100"))
        result = apply_fill(pos, fill("buy", "0.5", "90"))
        self.assertEqual(result.realized, D("5"))
        self.assertEqual(pos.qty, D("-0.5"))
        self.assertEqual(pos.avg_entry, D("100"))

    def test_fees_and_funding(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", fee="0.1"))
        ledger.apply(fill("sell", "1", "110", fee="0.1"))
        ledger.apply_funding(Funding(utc(), "BTC", D("0.05")))
        pos = ledger.position("BTC")
        self.assertEqual(pos.realized, D("10"))
        self.assertEqual(pos.fees, D("0.2"))
        self.assertAlmostEqual(float(pos.net), 9.85, places=12)

    def test_opening_long(self):
        ledger = Ledger(openings=[OpeningPosition("BTC", D("1"), D("100"))])
        result = ledger.apply(fill("sell", "1", "110"))
        self.assertEqual(result.realized, D("10"))
        self.assertEqual(ledger.position("BTC").qty, D("0"))
        summary = reconcile(ledger)[0]
        self.assertEqual(summary.opening_qty, D("1"))
        self.assertEqual(summary.opening_avg_entry, D("100"))

    def test_opening_short(self):
        ledger = Ledger(openings=[OpeningPosition("BTC", D("-1"), D("100"))])
        result = ledger.apply(fill("buy", "1", "90"))
        self.assertEqual(result.realized, D("10"))

    def test_duplicate_trade_id(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", tid="t1"))
        with self.assertRaises(DuplicateFillError):
            ledger.apply(fill("buy", "1", "100", tid="t1"))

    def test_apply_many_sorts_by_time(self):
        ledger = Ledger()
        ledger.apply_many(
            [
                fill("sell", "1", "110", t=utc(2)),
                fill("buy", "1", "100", t=utc(1)),
            ]
        )
        self.assertEqual(ledger.position("BTC").realized, D("10"))

    def test_funding_computed(self):
        event = Funding(
            utc(),
            "BTC",
            D("-0.01"),
            rate=D("0.0001"),
            position_qty=D("1"),
            mark_price=D("100"),
        )
        self.assertEqual(event.computed, D("-0.01"))
        self.assertEqual(event.reported, D("-0.01"))

    def test_funding_without_mark_has_no_computed(self):
        event = Funding(
            utc(), "BTC", D("0.01"), rate=D("0.0001"), position_qty=D("1")
        )
        self.assertIsNone(event.computed)

    def test_funding_amount_break(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", t=utc(1)))
        ledger.apply_funding(
            Funding(
                utc(1, 1),
                "BTC",
                D("0.02"),
                rate=D("0.0001"),
                position_qty=D("1"),
                mark_price=D("100"),
            )
        )
        summary = reconcile(ledger, tolerance=D("0.001"))[0]
        self.assertFalse(summary.ok)
        self.assertEqual([b.kind for b in summary.funding_breaks], ["amount"])
        self.assertEqual(summary.funding_breaks[0].delta, D("-0.03"))

    def test_funding_position_break(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", t=utc(1)))
        ledger.apply_funding(
            Funding(
                utc(1, 1),
                "BTC",
                D("0.01"),
                rate=D("0.0001"),
                position_qty=D("-1"),
                mark_price=D("100"),
                reported_amount=D("0.01"),
            )
        )
        summary = reconcile(ledger, tolerance=D("0.001"))[0]
        self.assertFalse(summary.ok)
        self.assertEqual([b.kind for b in summary.funding_breaks], ["position"])
        self.assertEqual(summary.funding_breaks[0].delta, D("2"))

    def test_funding_reconciles(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", t=utc(1)))
        ledger.apply_funding(
            Funding(
                utc(1, 1),
                "BTC",
                D("-0.01"),
                rate=D("0.0001"),
                position_qty=D("1"),
                mark_price=D("100"),
                reported_amount=D("-0.01"),
            )
        )
        summary = reconcile(ledger, tolerance=D("0.001"))[0]
        self.assertTrue(summary.ok)
        self.assertEqual(summary.funding_events, 1)
        self.assertEqual(summary.funding_computed, D("-0.01"))
        self.assertEqual(summary.funding_reported, D("-0.01"))
        self.assertEqual(summary.funding_delta, D("0"))

    def test_funding_aggregated_checks_position_range(self):
        # Aggregated rows report a mean over unpublished sample times. The mean
        # must still fall inside the day's position range.
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", t=utc(1)))
        ledger.apply_funding(
            Funding(
                utc(1, 1),
                "BTC",
                D("-0.01"),
                rate=D("0.0001"),
                position_qty=D("1"),
                reported_amount=D("-0.01"),
                samples=8,
            )
        )
        summary = reconcile(ledger, tolerance=D("0.001"))[0]
        self.assertTrue(summary.ok)
        self.assertEqual(summary.funding_position_checked, 0)
        self.assertEqual(summary.funding_position_range_checked, 1)
        self.assertEqual(summary.funding_position_skipped, 0)

    def test_funding_aggregated_outside_range_is_break(self):
        ledger = Ledger()
        ledger.apply(fill("buy", "1", "100", t=utc(1)))
        ledger.apply_funding(
            Funding(
                utc(1, 1),
                "BTC",
                D("-0.01"),
                rate=D("0.0001"),
                position_qty=D("-1"),
                reported_amount=D("-0.01"),
                samples=8,
            )
        )
        summary = reconcile(ledger, tolerance=D("0.001"))[0]
        self.assertFalse(summary.ok)
        self.assertEqual([b.kind for b in summary.funding_breaks], ["position_range"])
        self.assertEqual(summary.funding_breaks[0].delta, D("-2"))

    def test_funding_sign(self):
        self.assertEqual(funding_amount(D("1"), D("100"), D("0.0001")), D("-0.01"))
        self.assertEqual(funding_amount(D("-1"), D("100"), D("0.0001")), D("0.01"))

    def test_fill_rejects_naive_time(self):
        with self.assertRaises(ValueError):
            Fill(datetime(2026, 6, 1), "BTC", Side.BUY, D("1"), D("100"))


REAL_FILLS = Path("/root/defi-practice/hunt-kit/trading_edge/fills.csv")
REAL_JSON = Path("/root/defi-practice/hunt-kit/trading_edge/raw_fills.json")
REAL_FUNDING = Path("/root/defi-practice/hunt-kit/trading_edge/raw_funding.json")


class RealStatementTest(unittest.TestCase):
    @unittest.skipUnless(REAL_FILLS.exists(), "real Hyperliquid export not present")
    def test_real_hyperliquid_statement(self):
        fills = hyperliquid.read_fills(REAL_FILLS)
        ledger = Ledger()
        ledger.apply_many(fills)
        summaries = reconcile(ledger, tolerance=D("0.01"))
        self.assertEqual(
            {s.symbol for s in summaries}, {"BTC", "DOGE", "ETH", "HYPE", "XRP"}
        )
        self.assertEqual(sum(s.fills for s in summaries), len(fills))
        for summary in summaries:
            self.assertTrue(
                summary.ok,
                f"{summary.symbol} delta={summary.realized_delta} breaks={summary.breaks[:3]}",
            )

    @unittest.skipUnless(
        REAL_JSON.exists() and REAL_FUNDING.exists(),
        "real Hyperliquid fills/funding not present",
    )
    def test_real_hyperliquid_funding_statement(self):
        fills, _ = hyperliquid.read_fills_json(REAL_JSON)
        funding = hyperliquid.read_funding_json(REAL_FUNDING)
        ledger = Ledger()
        ledger.apply_many(fills, sort_by_time=False)
        for event in funding:
            ledger.apply_funding(event)
        summaries = reconcile(ledger, tolerance=D("0.01"))
        self.assertTrue(all(s.ok for s in summaries))
        self.assertEqual(
            sum(s.funding_position_checked for s in summaries), 24
        )
        self.assertEqual(
            sum(s.funding_position_range_checked for s in summaries), 18
        )
        self.assertEqual(
            sum(s.funding_position_skipped for s in summaries), 0
        )
        self.assertEqual(
            sum((s.funding for s in summaries), D("0")), D("-0.324821")
        )

    @unittest.skipUnless(REAL_JSON.exists(), "real Hyperliquid JSON not present")
    def test_real_hyperliquid_json_statement(self):
        fills, starts = hyperliquid.read_fills_json(REAL_JSON)
        self.assertEqual(set(starts.values()), {D("0")})
        ledger = Ledger()
        ledger.apply_many(fills, sort_by_time=False)
        summaries = reconcile(ledger, tolerance=D("0.01"))
        self.assertEqual(sum(s.fills for s in summaries), len(fills))
        for summary in summaries:
            self.assertTrue(
                summary.ok,
                f"{summary.symbol} delta={summary.realized_delta} breaks={summary.breaks[:3]}",
            )


if __name__ == "__main__":
    unittest.main()
