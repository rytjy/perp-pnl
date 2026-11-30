# perp-pnl

Independent perpetual-futures PnL, funding and fee reconciliation.

Status: **v0.0.1, closed out 2026-11-30**. Local only. No remote, no package
publication, no exchange connectivity, no order placement.

### Why it stops here

The first proof is done: a real Hyperliquid statement reconciles at 0.01 USDT
(236 fills, 43 funding rows, 40 unit tests). The planned second venue was HTX
fills, but there is no recoverable source: no local or VPS export exists and
the HTX futures API keys expired in 2026-09. Only the HTX funding-rate series
survives and is used as a separate constant-position sanity check. Without a
second real statement the "independent of any one exchange" claim is untested,
so the project is archived rather than published as more than a skeleton.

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

Add the real funding history:

```bash
PYTHONPATH=src python3 -m perp_pnl reconcile \
  --format hyperliquid-json \
  --fills /root/defi-practice/hunt-kit/trading_edge/raw_fills.json \
  --funding /root/defi-practice/hunt-kit/trading_edge/raw_funding.json \
  --funding-format hyperliquid-json
```

Expected: `result: OK`, 43 funding events booked, 24 individual rows
position-checked exactly, 19 aggregated rows range-checked. See limit 4.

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

Result at tolerance **0.01 USDT**: OK. 39 unit tests pass.

Funding history adds 43 events and **-0.329865 USDT** booked across BTC, DOGE,
ETH and HYPE. 24 rows are individual funding events and all 24 exact position
checks pass; 19 rows aggregate the samples of one funding day and are
range-checked (see limit 4). The combined run exits with `result: OK`.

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
3. **Funding amounts are booked, not independently recomputed.** Hyperliquid
   funding rows give `usdc`, `szi` and `fundingRate` but no mark price, so the
   amount comes from the statement. The independent check is the position for
   non-aggregated rows.
4. **Aggregated funding rows are only range-checkable.** 19 of 43 rows carry
   `nSamples` (1-18). Evidence from the live account: `08-07 00:00 ETH szi
   0.2863` matches a position held only `13:00-14:05` that same day, and
   `06-29 00:00 BTC szi -0.0134` matches a position held at `11:59-12:01`. So a
   row is a day aggregate stamped at the day start, `szi` is the mean position
   across samples whose timestamps are not published, and an exact instant check
   is impossible. These rows are checked for the necessary condition that `szi`
   lies inside that day's position range; all 19 pass. The 24 rows without
   `nSamples` are exact checks and all pass. The fills export itself is complete:
   the public API returns the same 236 fills, `userFillsByTime` over the gap
   windows returns none, and `startPosition` chains every fill once
   same-millisecond groups are ordered by `startPosition`. Reconstructing the
   exact sample means would need the unpublished sample times. The HTX rate
   series check (6,458 intervals) remains a separate constant-position sanity
   check.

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

## Funding statements

Canonical CSV:

```csv
ts,symbol,amount,rate,position_qty,mark_price,reported_amount
2026-06-26T08:00:00Z,BTC,-0.012,0.0001,0.002,60000,-0.012
```

`amount` is booked; `reported_amount` is optional. When `rate`,
`position_qty` and `mark_price` are all present, the computed amount is checked
against the reported amount. When `position_qty` is present, it is always
checked against the fill-derived position at that timestamp.

Hyperliquid raw history uses `--funding-format hyperliquid-json`. Amounts come
from `usdc`; `szi` is the statement position and is checked independently.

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
tests/             39 tests, including real fills and funding
examples/          canonical CSV samples
```

## Next steps

1. Reconstruct aggregate-window average positions for the 19 `nSamples` rows.
2. Add a second venue (HTX fills export) and compare the same engine.
3. Only after 1-2: package metadata, CI, and a public README without local paths.
