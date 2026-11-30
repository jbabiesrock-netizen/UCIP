# UCIP Audit & Roadmap

**Audit date:** 2026-11-22
**Audited artifact:** `ucp.zip` (89 files, 473 KB) + `salvage.zip` (11 files)
**Verdict:** This is the right project. Keep it. Stop rebuilding.

---

## 1. What was actually audited

Two archives were reviewed:

| Archive | Contents | Purpose |
| --- | --- | --- |
| `ucp.zip` | UnifiedCryptoPlatform, 89 files, no venv/git | The live project |
| `salvage.zip` | TNIC970 recovery notes, old project summaries, one Node liquidation bot | Historical context |

The full 42,259-line `Dev-inventory.txt` was also mapped to identify duplicate
project generations across the old machine.

---

## 2. Test baseline (the most important number)

```
104 passed, 6 subtests passed in 0.14s
```

Before this audit the project had 91 tests. Thirteen paper-trading/gate tests
were added during this pass, and one non-hermetic test was fixed (see §6).

The suite covers:

- Platform configuration loading and safety validation (`test_platform.py`)
- Reserve capacity, eligibility, pressure, summary classification
- Unified pressure integration across snapshots
- Borrower discovery pagination, snapshot writing, and safety flags
- Health-factor verification and account classification
- Paper ledger arithmetic, drawdown, and graduation-gate logic

**This is a real, working, tested codebase.** It is the only project in the
inventory with this property.

---

## 3. What works today

Verified by running the code, not by reading it:

| Capability | Status | Evidence |
| --- | --- | --- |
| `python main.py status` | Works | Prints component + safety matrix |
| `python main.py report` | Works | 21 Polygon Aave reserves classified |
| Dashboard backend | Works | `/`, `/styles.css`, `/app.js`, `/api/report` all HTTP 200 |
| Dashboard UI | Works | Renders 21 reserves, category cards, historical warning |
| Reserve analytics | Works | 7 within caps / 13 above caps / 1 uncapped / 16 restricted |
| Borrower discovery engine | Implemented, network-gated | Requires `.env`; fails closed without it |
| Health-factor verifier | Implemented | CLI takes one wallet address |
| Paper ledger + gate | **New** | 13 tests, CLI subcommands |

The dashboard correctly refuses to pretend two different block heights are one
market state. That `historical_comparison_warning` is a mark of maturity most
retail bots never reach.

---

## 4. What was missing (and is now fixed)

| Gap | Impact | Fix applied |
| --- | --- | --- |
| No `requirements.txt` | Not reproducible on a fresh Mac | Added |
| No `pyproject.toml` | No installable package, no test config | Added |
| `main.py` was a 143-byte stub | No way to drive the system | Full CLI with 5 command groups |
| Paper mode had no exit condition | **Root cause of the permanent paper loop** | `paper/` package + graduation gate |
| No paper P&L accounting | No evidence a strategy works | Append-only Decimal ledger |
| Test depended on personal `.env` | Suite failed on any other machine | Extracted `build_graph_url()` |
| `engines/trading/`, `risk/`, `contracts/reviewed/` empty | No execution layer | Intentionally left empty — see §7 |

---

## 5. Why you kept restarting (diagnosis)

The inventory shows the same Node bot set copied into at least seven trees:

```
lynux 2/                     lynux 2 copy/            tnic970/lynux copy/
Recovered Bots_Contracts/    My_Coding_History/Bots/  all-my-bots/
ARCHIVE FILES/mev-rebuild/
```

`LiquidationBot.sol` appears **197 times**. `FlashArbitrage.sol` 82 times.
This is not a storage problem. It is a *decision* problem: each restart forked
the entire tree instead of finishing one branch.

The salvage notes confirm the pattern. `LIVE-MODE-FIXED.md` celebrates
"SWITCHING TO LIVE MODE - REAL MONEY AT RISK" while the same document lists
three syntax errors (`Identifier 'provider' has already been declared`).
The system was declared live while it could not start. That is the failure
mode: **mode was treated as a switch, not as an earned state.**

The fix is structural, not motivational: a written gate that returns PASS/FAIL
from measured data. You cannot argue with a failing drawdown check.

---

## 6. Changes made in this pass

1. `requirements.txt` — `requests`, `python-dotenv`, `pytest`.
2. `pyproject.toml` — package metadata, `ucip` console script, pytest config.
3. `main.py` — rewritten as a real CLI: `status`, `report`, `dashboard`,
   `paper add|metrics|gate|reset`, `verify`.
4. `paper/ledger.py` — append-only JSONL ledger, `Decimal` money, derived
   metrics (win rate, net profit after gas, max drawdown, failed ratio, days).
5. `paper/gate.py` — `GateCriteria`, `GateResult`, `GraduationGate` with seven
   measurable criteria and a human-readable verdict.
6. `tests/test_paper_gate.py` — 13 new tests.
7. `engines/liquidation/borrower_discovery.py` — `build_graph_url()` extracted
   so URL construction is testable without secrets.
8. `tests/liquidation/test_borrower_discovery.py` — test made hermetic.
9. `.env.example` — documents required keys without exposing values.

Nothing was deleted. No old project was merged in.

---

## 7. Deliberate non-goals

`engines/trading/`, `risk/`, and `contracts/reviewed/` stay empty for now.
That is not neglect. It is sequencing.

Live execution is the single highest-risk component and the one that has
burned you repeatedly. It goes last, behind a gate, with a kill switch and
hard limits. Building it early is what produced seven forks.

---

## 8. Roadmap

### Phase 1 — Reproducible baseline ✅ (this pass)
- [x] `requirements.txt`, `pyproject.toml`
- [x] Green suite (104 tests)
- [x] Real CLI entrypoint
- [x] Documented env keys
- [ ] Commit this state and tag `v0.2.0`

### Phase 2 — Finish the intelligence loop (next, ~1–2 sessions)
- [ ] One pipeline command: `discover → verify → score → persist`
- [ ] Opportunity scoring module (`engines/liquidation/scoring.py`)
  - inputs: health factor, collateral value, debt value, close factor,
    liquidation bonus, estimated gas, DEX depth
  - output: expected net profit + confidence + rejection reason
- [ ] Persist scored opportunities to `data/onchain/opportunities/`
- [ ] Tests for scoring edge cases (HF exactly 1.0, zero debt, thin liquidity)

**Definition of done:** `python main.py scan` writes a timestamped JSON file of
ranked, scored opportunities from live Graph data, with every rejection
reason recorded.

### Phase 3 — Paper execution (the phase that unblocks you)
- [x] Ledger + metrics + gate scaffolding
- [ ] Wire the scanner's top opportunities into the ledger automatically
- [ ] Fill model: slippage + gas estimate per trade
- [ ] Daily paper run script (`scripts/paper_run.py`) safe to cron
- [ ] 14 days of continuous paper data

**Definition of done:** `python main.py paper gate` returns PASS from real
accumulated data, not hand-entered rows.

### Phase 4 — Dashboard v2
- [ ] Opportunities tab (ranked, with rejection reasons)
- [ ] Paper P&L tab (equity curve, drawdown, win rate)
- [ ] Gate status tab (which criteria pass/fail, live)

### Phase 5 — Shadow mode
- [ ] Read live chain state, simulate the exact transaction, send nothing
- [ ] Compare simulated vs. paper assumptions (gas, slippage)
- [ ] Log divergences; require 7 days of low divergence

### Phase 6 — Gated live execution
- [ ] Review one Solidity contract (`LiquidationBot.sol`) line by line
- [ ] Testnet deploy → fork test → tiny mainnet size
- [ ] Hard limits: max position, max daily loss, gas ceiling, kill switch
- [ ] Manual arm/disarm, never auto-start

---

## 9. Salvage decisions

| Item | Decision | Reason |
| --- | --- | --- |
| `TNIC970-RECOVERY/*.md` | **Keep as history** | Your story and family tree; useful context |
| `PROJECT_SUMMARY.md` | Keep as history | Documents prior generations |
| `lynux 2/enhanced-liquidation-bot-fixed.cjs` | **Reference only** | Port detection logic into Python; do not run it |
| `lynux 2/CURRENT-STATUS-FIX.md` | Keep as a cautionary record | Shows "93% success" claims from simulation |
| `lynux 2/LIVE-MODE-FIXED.md` | Keep as a cautionary record | Shows live declared while broken |
| 197× `LiquidationBot.sol` | **Archive, keep one** | Pick the newest reviewed copy in Phase 6 |
| Everything else | Archive untouched | No merge, no port |

---

## 10. Phase 3 — Liquidator + signals + learning center (DONE, v0.3.0)

The scope you actually asked for: *"the basic Liquidator and signals with a
dashboard I can build upon"*, plus the *"dream dashboard learning center."*

### 10.1 Liquidation economics — `engines/liquidation/scoring.py`
- Aave V3 close factor: 50% normally, **100% when HF < 0.95**.
- `net = (repay × bonus) − (repay × slippage) − gas`.
- Position value cap and a per-attempt risk cap, so one bug cannot size a
  trade larger than the collateral backing it.
- `score = net × (1 + urgency)`, urgency capped at 0.5 so an urgent-but-
  unprofitable position never outranks a profitable one.
- All money is `Decimal`. Floats are rejected outright.

### 10.2 Pipeline — `engines/liquidation/scanner.py`
`discover (Graph) → verify (RPC) → score → rank → persist` to
`data/onchain/opportunities/opportunities_<stamp>_block_<n>.json`.
Every report carries `read_only: true`, `wallet_used: false`,
`transaction_sent: false`. `--offline` runs the whole thing from committed
snapshots with no network at all.

### 10.3 Signals — `signals/`
- `patterns.py`: `Candle` geometry + 7 detectors + `PATTERN_LIBRARY` with
  plain-English explanations and the literal rule string.
- `engine.py`: EMA trend filter, ATR stops, 2:1 default target, explainable
  confidence. **A pattern alone is not a signal** — it must oppose the
  prevailing trend, and the stop must fit inside `max_stop_pct`.
- `examples.py`: canonical worked example per pattern, asserted against the
  real detector at import. A bad example breaks the build.

### 10.4 Learning center — `/learn`
Dark-neon page rendering all 7 patterns as SVG candlestick charts drawn from
real candle data, each labelled with its bias, rule, and explanation. Same
detector as the signal engine. Also deployable as a static snapshot
(`learn.json` + `learn.html`) with no server.

### 10.5 Verification
148 tests green. `scan --offline` produces a persisted report. `signals`
finds a shooting star, a hammer, and a dragonfly doji in the committed sample.

---

## 11. One-line answer to "where do I go from here"

Commit `v0.3.0`. Then make the scanner **write into the paper ledger by
itself** (`scan --paper`), so the graduation gate starts accumulating real
simulated history instead of waiting for hand-entered trades. Do not touch
Solidity until `paper gate` passes on real data.

---

## Phase 4 — Runnable install + Opportunities view (DONE, v0.3.0)

### 12.1 One-command install
`setup.sh` creates/reuses `.venv`, installs requirements, seeds `.env` only if
absent, runs the test suite, and smoke-tests `status` + `report`. It is
idempotent: a second run reuses the environment and leaves `.env` untouched.
`docs/SETUP_MAC.md` covers Homebrew Python, Gatekeeper quarantine, the
`externally-managed-environment` pip trap, and VS Code interpreter selection.

### 12.2 Opportunities dashboard page
`scan` already wrote scored reports to `data/onchain/opportunities/`, but there
was no way to read them. `/opportunities` now renders the latest report plus the
last 12 on disk: accounts scored, liquidatable, profitable, potential net
profit, capital required, and a ranked table (wallet, health factor, debt,
collateral, close factor, repay, net profit, status). The browser does no
re-scoring — it displays exactly what the engine wrote. With no reports it shows
the command to run rather than a blank table.

### 12.3 Honest limit still standing
A scored opportunity is a *prediction*. Nothing on this page is credited as
realised profit, and the paper ledger is still not auto-fed from scanner output.
That remains the next milestone (`scan --paper`), and it must record the
prediction, then observe the actual outcome, before crediting anything.

---

## Phase 5 — The prediction loop (DONE, v0.4.0)

### 13.1 The problem this fixes
Until now the graduation gate could never move. It counts executed paper
trades, and nothing wrote to the ledger, so every run showed zero. The obvious
"fix" would have been to feed scanner output straight into the ledger as
profit. That is precisely the move that made the old projects feel successful
while losing money: a prediction was being recorded as a result.

### 13.2 The three-step loop
`paper/predictions.py` is an append-only event log of claims.
`paper/settlement.py` decides what happened to each one.

1. `scan --paper` writes a prediction with status `pending`. Nothing is
   credited. The CLI says so out loud: *"These are claims, not results."*
2. `paper observe` re-reads each wallet and records an observation:
   `confirmed`, `missed`, or `expired`.
3. Only a `confirmed` prediction becomes a trade, credited at the **observed**
   gross profit. A `missed` prediction becomes a trade with zero gross and the
   modelled gas cost, i.e. a small real loss. An `expired` prediction produces
   no trade at all but stays visible in the stats.

### 13.3 Guards against self-deception
- **Observed, not predicted.** The credit is recomputed from the position as
  it is now. If the borrower repaid most of the debt, the credit shrinks. It
  can never grow beyond what was observed.
- **Stale observations refused.** `require_newer_block` rejects any snapshot at
  or below the prediction's block. Re-reading the same block would let every
  prediction confirm itself.
- **No double credit.** `PaperTrade.prediction_id` is checked against the
  ledger before settling, so running `observe` twice cannot inflate the record.
- **Gas on a miss.** A miss costs the modelled gas of a submitted attempt,
  which is stated in the trade note. This makes results worse than a fantasy
  version, which is the point.
- **Reset clears both.** `paper reset` wipes predictions alongside trades,
  because leaving settled predictions behind would make a fresh ledger unable
  to re-settle them.

### 13.4 What it looks like
Using the labelled fixture in `data/samples/paper_loop/`:

```
Total 2  |  confirmed 1  missed 1  expired 0  pending 0
Hit rate: 50.0% of resolved predictions (1/2)
Expected net (USD): 3599  |  Realized gross on confirmed (USD): 2000
```

The scan claimed $3,599. Reality delivered $2,000. The dashboard renders that
gap explicitly: *"The scan over-claimed by $1,599.00. That gap is why
predictions are never written straight into profit."*

The gate now moves for the first time:

```
[FAIL] Days of paper trading: 0 (>= 14)
[FAIL] Executed paper trades: 2 (>= 100)
[FAIL] Win rate: 0.5 (>= 0.55)
[PASS] Net profit after gas: 1999 (> 0)
[PASS] Max drawdown: 0.0002501 (<= 0.15)
[PASS] Failed-trade ratio: 0 (<= 0.1)
[PASS] Distinct strategies tested: 1 (>= 1)
```

Three criteria still failing, and the win rate is honestly 50% because one of
two predictions evaporated. That is a real starting line.

### 13.5 Bug found by the fixture
`LiquidationOpportunity.to_dict()` never included `score`, because `score` is a
property and `asdict()` cannot see properties. The CLI printed `score` for
every profitable opportunity, so `scan` would have crashed the first time it
found one. It never fired before because the committed snapshots contain no
liquidatable positions. Fixed, with a regression test.

### 13.6 Test coverage
34 new tests in `tests/test_predictions.py`, covering validation, event-log
folding, corrupt-log handling, every resolution branch, the observed-not-
predicted rule, double-credit prevention, stale-block refusal, dry runs, and
the fixture loop end to end. Total: **182 passing**.

---

## Phase 6 — Paper P&L (DONE, v0.5.0)

### 14.1 Why this came before anything else

The graduation gate reads the ledger, and the ledger was finally being written
by settlement. But there was no way to *look* at it. A trader who cannot see
their equity curve cannot tell a good week from a lucky one, and a dashboard
that hides the gap between claim and reality is the same trap the earlier
projects fell into.

### 14.2 What was built

- `paper/pnl.py` — pure derivation layer. Takes trades in, returns summary,
  equity curve, drawdown, per-strategy and per-day breakdowns, and the recent
  trade list. No storage, no caching, no floats for money.
- `paper pnl` CLI command, with `--json` for piping.
- `/api/pnl` on the dashboard backend, tolerant of a missing or corrupt ledger.
- `/pnl` page: stat strip, over-claim callout, inline-SVG equity curve,
  prediction accuracy, strategy table, daily table, recent trades.

### 14.3 Decisions worth recording

**Derived, never stored.** There is no `totals.json`. Every load recomputes
from `ledger.jsonl`. Slower, and correct.

**Empty is a first-class state.** With no trades the page shows the two commands
that would create some. It does not render zeros, because a zero looks like a
result and an absent number does not.

**Drawdown only against a positive peak.** A curve that never rises above zero
has no meaningful drawdown; dividing by a non-positive peak would produce
nonsense or a crash.

**The over-claim is displayed, not buried.** If scans claimed more than
settlement delivered, the page says so in a callout at the top. That number is
the honest measure of how optimistic the scanner is.

### 14.4 Verification

- 206 tests pass, 24 of them new in `tests/test_pnl.py`.
- Covered: empty payload, gas arithmetic, over-claim sign in both directions,
  zero-net counted as a loss, failed/skipped excluded from money, curve
  accumulation, drawdown against running peak, drawdown ignoring recovery,
  grouping and sorting, unreadable timestamps, recent-list ordering and limit,
  prediction passthrough, string-typed money, JSON serialisability.
- Fixture run produces: 2 trades, 1W/1L, net 1999, gas 1, expected 3599,
  over-claim 1599, max drawdown 0.025%.
