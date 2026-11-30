# perp-pnl

Independent perpetual-futures PnL, funding and fee reconciliation.

Status: **v0.0.1 skeleton**. Local only. No remote, no package publication, no
exchange connectivity, no order placement.

## Why

freqtrade, hummingbot and nautilus_trader each compute funding/PnL their own way
and disagree with exchange statements (hummingbot#7591, nautilus#4937,
ccxt#27155). This package is one independent ledger: fills in, statement out.

## What it does

- Average-cost position accounting, including add, reduce and flip.
- Signed funding payments (`positive = credited`).
- Fee tracking and net PnL.
- Per-fill reconciliation against an exchange-provided `closedPnl`.
- Markdown and JSON reports; non-zero exit on breaks.
- Adapters: Hyperliquid fills CSV, canonical fills/funding CSV, HTX funding-rate CSV.

## What it does not do

- No API keys, no network calls, no order execution.
- No FIFO/LIFO tax lots (average cost only, matching most perp UIs).
- No cross-margin interest, borrow, options or spot.
- No claim of exchange parity beyond the fields present in the statement.
- No automatic inference of opening cost basis. A mid-window start must be
  supplied explicitly via `--openings`; the Hyperliquid JSON adapter refuses to
  proceed without it.

## Quick start

No install required:

```bash
cd /root/perp-pnl
PYTHONPATH=src python3 -m unittest discover -s tests -v
```

Reconcile the real Hyperliquid export used for the first proof. The raw JSON is
authoritative because it carries `startPosition`; the CSV path preserves file
order and is kept for compatibility:

```bash
PYTHONPATH=src python3 -m perp_pnl reconcile \
  --format hyperliquid-json \
  --fills /root/defi-practice/hunt-kit/trading_edge/raw_fills.json
```

Expected tail: `result: OK`. Exit code 0.

For a statement that truly starts mid-position, add an opening basis:

```bash
PYTHONPATH=src python3 -m perp_pnl reconcile \
  --format hyperliquid-json \
  --fills /root/defi-practice/hunt-kit/trading_edge/raw_fills.json \
  --openings openings.csv
```

Check a funding-rate series (real HTX BTC rates, constant-position assumption):

```bash
PYTHONPATH=src python3 -m perp_pnl funding \
  --format htx \
  --file /root/.openclaw/workspace/htx_btc_funding.csv \
  --symbol BTC --position-qty -0.01 --mark-price 60000
```

## Verified run (2026-11-30)

Source: `/root/defi-practice/hunt-kit/trading_edge/raw_fills.json`
(236 fills, 5 symbols, Hyperliquid). The CSV export produces the same table.

| symbol | fills | computed realized | statement closedPnl | delta | fees | breaks |
|---|---:|---:|---:|---:|---:|---:|
| BTC | 119 | 7.585 | 7.576831 | 0.008169 | 13.961043 | 0 |
| DOGE | 3 | -5.111192 | -5.111192 | 0 | 0.178138 | 0 |
| ETH | 91 | -6.26044 | -6.258334 | -0.002106 | 5.144509 | 0 |
| HYPE | 19 | 3.33396 | 3.33396 | 0 | 0.746219 | 0 |
| XRP | 4 | 0.0287 | 0.0287 | 0 | 0.018971 | 0 |

Result at tolerance **0.01 USDT**: OK. 30 unit tests pass.

### Honest limits of this proof

1. **BTC per-fill deviations up to 0.0017 USDT.** At 1e-6 tolerance there are 32
   BTC breaks. The pattern indicates the exchange derives `closedPnl` from an
   internal cost basis rounded differently from exact weighted average. A
   simple 0.1 or 6-significant-digit truncation does not reproduce it; the exact
   Decimal average is the more defensible model. Statement-level tolerance is
   therefore 0.01, not 1e-6.
2. **The CSV is not in execution order.** Same-millisecond fills are permuted
   (ETH's first four rows are one example). The JSON adapter reconstructs the
   true order from `startPosition`; it shows all five symbols start flat. The
   CSV path preserves file order, which happens to reconcile here because the
   permuted fills only reduce a position, but it is not authoritative for flips.
   Opening-basis support exists for statements that truly start mid-position and
   is covered by unit tests.
3. **Funding is absent from this export.** The HTX funding check runs on a real
   rate series (6,458 intervals, 2020-10-21 to 2026-08-15) but uses a constant
   position/mark assumption. End-to-end funding reconciliation needs a statement
   with funding rows.

## Opening positions

If the statement starts with an open position, supply it explicitly:

```csv
symbol,qty,avg_entry
ETH,0.0624,2100.0
```

`qty` is signed (> 0 long, < 0 short); `avg_entry` is the cost basis in quote
currency. Numbers above are illustrative, not from the real account.

The Hyperliquid JSON adapter checks every fill's `startPosition` against the
position reconstructed from previous fills and fails on a gap. If a symbol starts
non-flat and no opening is supplied, the command exits with the required symbols
and quantities instead of silently assuming a flat start.

## Sign conventions

| Quantity | Convention |
|---|---|
| `Fill.qty` | always positive |
| `Fill.side` | BUY increases, SELL decreases |
| `Position.qty` | > 0 long, < 0 short |
| `realized` | quote currency, gross of fees |
| `fee` | positive cost |
| `funding` | positive = credited |
| `net` | realized - fees + funding |

Rate-based funding: `amount = -(position_qty * mark_price * rate)`.
Positive rate makes longs pay.

## CSV formats

Canonical fills:

```csv
ts,symbol,side,qty,price,fee,trade_id,exchange_pnl
2026-06-26T05:55:05Z,BTC,buy,0.002,59896.0,0.053906,t1,0
```

Canonical funding:

```csv
ts,symbol,amount,rate,position_qty,mark_price
2026-06-26T08:00:00Z,BTC,-0.012,0.0001,0.002,60000
```

Hyperliquid fills: `dt,coin,dir,side,px,sz,fee,closedPnl`; `A` is sell (ask),
`B` is buy (bid). HTX funding rates: `ts` (epoch ms), `funding_rate`.

## Layout

```
src/perp_pnl/
  models.py        Fill, Funding, FundingRate, OpeningPosition, Position, Side
  engine.py        apply_fill, funding_amount, Ledger (with opening positions)
  reconcile.py     per-fill and aggregate comparison
  cli.py           reconcile / funding commands
  adapters/        canonical.py, hyperliquid.py, htx.py
tests/             30 tests, including the real export
examples/          canonical CSV samples
```

## Next steps

1. Funding statement adapter; reconcile `funding` against exchange rows.
2. Add a second venue (HTX fills export) and compare the same engine.
3. Only after 1-2: package metadata, CI, and a public README without local paths.
