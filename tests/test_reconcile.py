import sys
import unittest
from datetime import datetime, timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perp_pnl.engine import Ledger
from perp_pnl.models import Fill, Side
from perp_pnl.reconcile import format_markdown, reconcile


def fill(side, qty, price, pnl, day=1):
    return Fill(
        datetime(2026, 6, day, tzinfo=timezone.utc),
        "BTC",
        Side.parse(side),
        D(qty),
        D(price),
        D("0"),
        None,
        None if pnl is None else D(pnl),
    )


class ReconcileTest(unittest.TestCase):
    def test_match(self):
        ledger = Ledger()
        ledger.apply_many(
            [fill("buy", "1", "100", "0", 1), fill("sell", "1", "110", "10", 2)]
        )
        summary = reconcile(ledger)[0]
        self.assertEqual(summary.computed_realized, D("10"))
        self.assertEqual(summary.reported_realized, D("10"))
        self.assertEqual(summary.realized_delta, D("0"))
        self.assertTrue(summary.ok)

    def test_break(self):
        ledger = Ledger()
        ledger.apply_many(
            [fill("buy", "1", "100", "0", 1), fill("sell", "1", "110", "9.5", 2)]
        )
        summary = reconcile(ledger)[0]
        self.assertFalse(summary.ok)
        self.assertEqual(len(summary.breaks), 1)
        self.assertEqual(summary.breaks[0].delta, D("0.5"))

    def test_partial_statement_skips_aggregate(self):
        ledger = Ledger()
        ledger.apply_many(
            [fill("buy", "1", "100", "0", 1), fill("sell", "1", "110", None, 2)]
        )
        summary = reconcile(ledger)[0]
        self.assertIsNone(summary.reported_realized)
        self.assertEqual(summary.compared_fills, 1)
        self.assertTrue(summary.ok)

    def test_markdown_contains_result(self):
        ledger = Ledger()
        ledger.apply_many(
            [fill("buy", "1", "100", "0", 1), fill("sell", "1", "110", "10", 2)]
        )
        text = format_markdown(reconcile(ledger), D("0.000001"))
        self.assertIn("result: OK", text)


if __name__ == "__main__":
    unittest.main()
