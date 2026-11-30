import contextlib
import io
import json
import os
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "src"))

from perp_pnl import cli


def write_temp(text: str, suffix: str = ".json") -> str:
    fd, path = tempfile.mkstemp(suffix=suffix)
    with os.fdopen(fd, "w") as fh:
        fh.write(text)
    return path


class CliOpeningTest(unittest.TestCase):
    def test_missing_basis_exits(self):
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
            }
        ]
        path = write_temp(json.dumps(data))
        try:
            with self.assertRaises(SystemExit) as ctx:
                cli.main(
                    ["reconcile", "--format", "hyperliquid-json", "--fills", path]
                )
        finally:
            os.unlink(path)
        self.assertIn("opening basis required", str(ctx.exception))

    def test_with_opening_basis_passes(self):
        data = [
            {
                "coin": "BTC",
                "time": 1782453305791,
                "side": "A",
                "px": "110.0",
                "sz": "1",
                "startPosition": "1",
                "closedPnl": "10.0",
                "fee": "0",
                "tid": 1,
            }
        ]
        json_path = write_temp(json.dumps(data))
        op_path = write_temp("symbol,qty,avg_entry\nBTC,1,100\n", suffix=".csv")
        try:
            out = io.StringIO()
            with contextlib.redirect_stdout(out):
                code = cli.main(
                    [
                        "reconcile",
                        "--format",
                        "hyperliquid-json",
                        "--fills",
                        json_path,
                        "--openings",
                        op_path,
                    ]
                )
        finally:
            os.unlink(json_path)
            os.unlink(op_path)
        self.assertEqual(code, 0)
        self.assertIn("result: OK", out.getvalue())
        self.assertIn("opening basis: BTC 1 @ 100", out.getvalue())


if __name__ == "__main__":
    unittest.main()
