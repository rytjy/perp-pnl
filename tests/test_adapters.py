import os
import sys
import tempfile
import unittest
from datetime import timezone
from decimal import Decimal as D
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perp_pnl.adapters import canonical, htx, hyperliquid
from perp_pnl.models import Side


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


if __name__ == "__main__":
    unittest.main()
