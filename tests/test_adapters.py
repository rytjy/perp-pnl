import json
import os
import sys
import tempfile
import unittest
from datetime import timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perp_pnl.adapters import canonical, htx, hyperliquid
from perp_pnl.models import OpeningPosition, Side

REAL_FUNDING = Path("/root/defi-practice/hunt-kit/trading_edge/raw_funding.json")


def write_temp(text: str) -> str:
    fd, path = tempfile.mkstemp(suffix=".csv")
    with os.fdopen(fd, "w", newline="") as fh:
        fh.write(text)
    return path


class CanonicalTest(unittest.TestCase):
    def test_read_fills(self):
        path = write_temp(
            "ts,symbol,side,qty,price,fee,trade_id,exchange_pnl\n"
            "2026-06-26T05:55:05Z,BTC,buy,0.002,59896.0,0.05,t1,0\n"
        )
        try:
            fills = canonical.read_fills(path)
        finally:
            os.unlink(path)
        self.assertEqual(len(fills), 1)
        self.assertEqual(fills[0].side, Side.BUY)
        self.assertEqual(fills[0].exchange_pnl, D("0"))
        self.assertEqual(fills[0].ts.tzinfo, timezone.utc)

    def test_missing_columns_fail(self):
        path = write_temp("ts,symbol,side,qty\n2026-06-26T05:55:05Z,BTC,buy,1\n")
        try:
            with self.assertRaises(ValueError):
                canonical.read_fills(path)
        finally:
            os.unlink(path)

    def test_unknown_side_fails(self):
        path = write_temp(
            "ts,symbol,side,qty,price\n2026-06-26T05:55:05Z,BTC,hold,1,100\n"
        )
        try:
            with self.assertRaises(ValueError):
                canonical.read_fills(path)
        finally:
            os.unlink(path)


class HyperliquidTest(unittest.TestCase):
    def test_read_fills(self):
        path = write_temp(
            "dt,coin,dir,side,crossed,px,sz,notional,closedPnl,fee,net,r\n"
            "2026-06-26 05:55:05,BTC,Open Short,A,True,59896.0,0.002,119.792,0.0,0.053906,-0.053906,-0.00045\n"
            "2026-06-26 05:56:12,BTC,Close Short,B,True,59890.0,0.004,239.56,0.058,0.107802,-0.049802,-0.0002\n"
        )
        try:
            fills = hyperliquid.read_fills(path)
        finally:
            os.unlink(path)
        self.assertEqual(len(fills), 2)
        self.assertEqual(fills[0].side, Side.SELL)
        self.assertEqual(fills[1].side, Side.BUY)
        self.assertEqual(fills[1].exchange_pnl, D("0.058"))


class HtxTest(unittest.TestCase):
    def test_read_funding_rates(self):
        path = write_temp(
            "ts,funding_rate\r\n1603296000000,0.000100000000000000\r\n"
            "1603324800000,-0.000200000000000000\r\n"
        )
        try:
            rates = htx.read_funding_rates(path, "BTC")
        finally:
            os.unlink(path)
        self.assertEqual(len(rates), 2)
        self.assertEqual(rates[0].rate, D("0.0001"))
        self.assertEqual(rates[1].rate, D("-0.0002"))

    def test_out_of_order_fails(self):
        path = write_temp(
            "ts,funding_rate\n1603324800000,0.0001\n1603296000000,0.0001\n"
        )
        try:
            with self.assertRaises(ValueError):
                htx.read_funding_rates(path, "BTC")
        finally:
            os.unlink(path)


class OpeningsTest(unittest.TestCase):
    def test_read_openings(self):
        path = write_temp("symbol,qty,avg_entry\nBTC,1,100\nETH,-0.5,2000\n")
        try:
            openings = canonical.read_openings(path)
        finally:
            os.unlink(path)
        self.assertEqual(openings["BTC"], OpeningPosition("BTC", D("1"), D("100")))
        self.assertEqual(openings["ETH"].qty, D("-0.5"))

    def test_duplicate_symbol_fails(self):
        path = write_temp("symbol,qty,avg_entry\nBTC,1,100\nBTC,2,100\n")
        try:
            with self.assertRaises(ValueError):
                canonical.read_openings(path)
        finally:
            os.unlink(path)


class FundingJsonTest(unittest.TestCase):
    def test_read_funding_fixture(self):
        data = [
            {
                "time": 1000,
                "delta": {
                    "type": "funding",
                    "coin": "BTC",
                    "usdc": "0.01",
                    "szi": "-1",
                    "fundingRate": "0.0001",
                },
            }
        ]
        path = write_temp(json.dumps(data))
        try:
            events = hyperliquid.read_funding_json(path)
        finally:
            os.unlink(path)
        self.assertEqual(len(events), 1)
        self.assertEqual(events[0].amount, D("0.01"))
        self.assertEqual(events[0].position_qty, D("-1"))
        self.assertIsNone(events[0].computed)

    @unittest.skipUnless(REAL_FUNDING.exists(), "real funding history not present")
    def test_read_real_funding(self):
        events = hyperliquid.read_funding_json(REAL_FUNDING)
        self.assertEqual(len(events), 42)
        self.assertEqual(
            sum((e.amount for e in events), D("0")), D("-0.324821")
        )
        self.assertEqual(
            {e.symbol for e in events}, {"BTC", "DOGE", "ETH", "HYPE"}
        )
        self.assertEqual(sum(1 for e in events if e.samples is None), 24)
        self.assertEqual(sum(1 for e in events if e.samples is not None), 18)


class HyperliquidJsonTest(unittest.TestCase):
    def test_read_json_and_starts(self):
        data = [
            {
                "coin": "ETH",
                "time": 1782453305791,
                "side": "B",
                "px": "1900.0",
                "sz": "0.001",
                "startPosition": "0.0624",
                "closedPnl": "0.0",
                "fee": "0.001",
                "tid": 1,
            },
            {
                "coin": "ETH",
                "time": 1782453327475,
                "side": "A",
                "px": "1910.0",
                "sz": "0.001",
                "startPosition": "0.0634",
                "closedPnl": "0.0104",
                "fee": "0.001",
                "tid": 2,
            },
        ]
        path = write_temp(json.dumps(data))
        try:
            fills, starts = hyperliquid.read_fills_json(path)
        finally:
            os.unlink(path)
        self.assertEqual(starts["ETH"], D("0.0624"))
        self.assertEqual(len(fills), 2)
        self.assertEqual(fills[1].side, Side.SELL)

    def test_same_timestamp_is_reordered(self):
        data = [
            {"coin": "ETH", "time": 1000, "side": "B", "px": "100", "sz": "0.0157", "startPosition": "0.0467", "closedPnl": "0", "fee": "0", "tid": 1},
            {"coin": "ETH", "time": 1000, "side": "B", "px": "100", "sz": "0.0067", "startPosition": "0.0", "closedPnl": "0", "fee": "0", "tid": 2},
            {"coin": "ETH", "time": 1000, "side": "B", "px": "100", "sz": "0.04", "startPosition": "0.0067", "closedPnl": "0", "fee": "0", "tid": 3},
            {"coin": "ETH", "time": 1000, "side": "B", "px": "100", "sz": "0.0006", "startPosition": "0.0624", "closedPnl": "0", "fee": "0", "tid": 4},
        ]
        path = write_temp(json.dumps(data))
        try:
            fills, starts = hyperliquid.read_fills_json(path)
        finally:
            os.unlink(path)
        self.assertEqual(starts["ETH"], D("0"))
        self.assertEqual([f.qty for f in fills], [D("0.0067"), D("0.04"), D("0.0157"), D("0.0006")])

    def test_start_position_gap_fails(self):
        data = [
            {
                "coin": "BTC",
                "time": 1782453305791,
                "side": "B",
                "px": "100.0",
                "sz": "1",
                "startPosition": "0",
                "closedPnl": "0",
                "fee": "0",
                "tid": 1,
            },
            {
                "coin": "BTC",
                "time": 1782453327475,
                "side": "B",
                "px": "100.0",
                "sz": "1",
                "startPosition": "0.5",
                "closedPnl": "0",
                "fee": "0",
                "tid": 2,
            },
        ]
        path = write_temp(json.dumps(data))
        try:
            with self.assertRaises(ValueError):
                hyperliquid.read_fills_json(path)
        finally:
            os.unlink(path)


if __name__ == "__main__":
    unittest.main()
