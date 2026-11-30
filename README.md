## Keep dreaming. Keep building. Never lose that spark. ❤️❤️🚀

# Unified Crypto Intelligence Platform (UCIP)

Read-only Aave research, liquidation intelligence, and a paper-trading phase
with a written graduation gate. Chain-agnostic: Polygon is the regression
baseline, Monad is the primary venue.

**Version 0.5.0** · Python 3.11+ · 278 tests passing

---

## Why this project exists

This is the consolidation of years of trading-bot experiments into one codebase
that can actually be finished. It is intentionally **read-only**: no wallet
connections, no private keys, no transactions, no automated execution.

The guiding rule is simple: *live trading is earned, not switched on.*

---

## Quick start

**macOS:** see [`docs/SETUP_MAC.md`](docs/SETUP_MAC.md) for the full walkthrough,
or just run the script:

```bash
git clone https://github.com/jbabiesrock-netizen/UCIP.git ucip
cd ucip
chmod +x setup.sh && ./setup.sh
```

The repository is private, so the clone needs authentication — see
[`docs/SETUP_MAC.md`](docs/SETUP_MAC.md) §1 for `gh auth login`, token, and zip
options.

Manual install (any OS):

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt

python main.py status      # component + safety matrix
python main.py report      # 21 Polygon Aave reserves, classified
python main.py dashboard   # local read-only UI at http://127.0.0.1:8765
python main.py scan --offline   # score liquidation opportunities
python main.py signals --candles data/samples/ethusdt_1h_sample.json
python3 -m pytest          # 278 tests
```

Verify a borrower on any chain in the registry:

```bash
python main.py verify 0x... --chain monad
```

For live data commands (`verify`, `scan`), copy `.env.example` to `.env` and
fill in your own keys. `.env` is git-ignored.

---

## Commands

| Command | What it does |
| --- | --- |
| `python main.py status` | Platform components and safety switches |
| `python main.py report [--json]` | Reserve intelligence from local snapshots |
| `python main.py dashboard` | Serve the read-only dashboard |
| `python main.py verify 0x... [--chain monad]` | Verify one borrower's health factor on any registered chain |
| `python main.py paper add ...` | Record a simulated trade |
| `python main.py paper metrics` | Win rate, net profit, drawdown, days |
| `python main.py paper gate` | Pass/fail against graduation criteria |
| `python main.py paper reset` | Clear the paper ledger |
| `python main.py scan [--offline] [--chain monad]` | Discover → verify → score → persist opportunities |
| `python main.py scan --offline --paper` | Also record profitable finds as **pending predictions** |
| `python main.py paper predictions` | Show every prediction and how it resolved |
| `python main.py paper observe [--offline]` | Re-check pending predictions and settle them |
| `python main.py paper pnl [--json]` | Equity curve, drawdown, per-strategy and per-day P&L |
| `python main.py signals --candles f.json` | Candlestick signals with stop/target |

### Dashboard pages

| Page | What it is |
| --- | --- |
| `/` | Reserve intelligence: 21 Polygon Aave reserves, classified |
| `/opportunities` | **Liquidation Opportunities** — scan reports, plus predicted vs actual |
| `/learn` | **Candle Learning Center** — 7 patterns, drawn from real data |

### The prediction loop

`scan` says an opportunity exists. That is a **claim**, not a result, and the
platform refuses to treat it as one. The loop is three steps and the order is
the whole point:

```bash
# 1. record the claim
python main.py scan --offline --paper

# 2. look again, later
python main.py paper observe --offline

# 3. only now does anything reach the ledger
python main.py paper metrics
```

A prediction is credited only if a **later** look at the same wallet shows the
position was still liquidatable and still profitable. The credit is the profit
*observed then*, never the profit hoped for. If the position recovered, the
prediction is recorded as missed and earns nothing but the modelled gas cost of
a submitted attempt. If the wallet cannot be re-read, the prediction expires
and produces no trade at all.

An observation from the same block as the prediction is refused outright: it
proves nothing about what happened next, and accepting it would let every
prediction confirm itself.

To see the loop work end to end without touching real data, use the labelled
fixture:

```bash
python main.py scan --offline --snapshots-dir data/samples/paper_loop/prediction --paper
python main.py paper observe --offline --snapshots-dir data/samples/paper_loop/observation
python main.py paper predictions
```

That fixture is two borrowers at block 1000. One is still underwater at block
1100 and confirms; one is topped up by its borrower and misses. The scan claims
$3,599 and reality delivers $2,000, which is exactly the lesson.

The Opportunities page reads the same JSONL-style reports that `scan` writes to
`data/onchain/opportunities/`, so what you see is exactly what the engine
produced — no re-scoring in the browser, no invented numbers. If no scan has run
yet it shows the command to run instead of an empty table.

### Paper P&L

`python main.py paper pnl` (or `/pnl` in the dashboard) answers the only
question that matters: is this thing actually making money after gas?

Everything on that page is **derived**, never stored. The ledger holds raw
trades; the equity curve, drawdown, win rate, per-strategy and per-day tables
are recomputed from those trades every time the page loads. That means a number
can always be traced back to the records that produced it, and there is no
cached total that can drift away from reality.

Three figures are worth understanding:

- **Net after gas** — realized profit minus gas actually paid. This is the one
  the graduation gate reads.
- **Max drawdown** — the worst peak-to-trough fall of the cumulative curve,
  measured only against a positive peak. A curve that never rises has no
  drawdown to report, and the page says zero rather than dividing by nothing.
- **Over-claim** — what the scans expected minus what settlement realized. It is
  normally positive. The page states it plainly instead of hiding it, because
  that gap is the entire reason predictions are not written straight into
  profit.

With an empty ledger the page does not show a confident row of zeros. It shows
the two commands that would fill it. A P&L screen that invents numbers is worse
than a blank one.

The learning center and the signal engine share one detector
(`signals/patterns.py`). Every example on the page is verified against that
detector at import time, so the page cannot drift from the trading logic.

---

## Layout

```
core/          Platform config + unified analytics report
analytics/     Aave reserve snapshot, capacity, eligibility, pressure, summary
engines/
  liquidation/ Discovery (Graph), verifier (RPC), scoring, scanner
  trading/     (intentionally empty until Phase 6)
signals/       Candlestick patterns, signal engine, verified examples  ← new
dashboard/     Local read-only backend + frontend (4 pages)
paper/         Paper ledger, predictions, settlement, P&L, graduation gate
data/onchain/  Timestamped, block-numbered research snapshots
data/samples/  Committed OHLCV sample so `signals` runs offline
docs/          Audit & roadmap, paper-trading spec, dev journal
tests/         148 tests
```

---

## Safety model

- Read-only by default. `liquidation.execution_enabled` must be false.
- `Platform.validate_config()` refuses to start if live flags are set.
- No private keys are read or required.
- The paper layer never touches the network.
- Dashboard binds to `127.0.0.1` only.

---

## Where to go next

Read `docs/AUDIT_AND_ROADMAP.md` for the full audit and the phased plan, and
`docs/PAPER_TRADING_SPEC.md` for how paper mode ends.

**Where it stands:** the liquidator pipeline runs end to end
(`discover → verify → score → persist`), and the signal engine produces
stop/target/confidence from real candles. Both are read-only.

**Next milestone:** feed scanner output into the paper ledger automatically so
every simulated liquidation is recorded without hand-entry. Then the gate has
something real to judge. No Solidity until the gate passes on real data.

---

## Mission

A unified platform for cryptocurrency trading intelligence, MEV research, and
liquidation opportunity monitoring — built to be finished, not restarted.
