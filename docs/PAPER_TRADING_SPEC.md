# Paper Trading & Graduation Spec

This document defines what "paper mode" means in UCIP, how trades are recorded,
and — critically — **the exact conditions under which paper mode ends.**

The old projects treated live mode as a switch. That is why they were declared
live while still throwing syntax errors. Here, live is a state you *earn* with
measured evidence, and a human still has to sign off.

---

## 1. What paper mode is

Paper mode is a measurement phase. It answers one question:

> Does this strategy make money after gas, consistently, with bounded risk?

It does **not** connect a wallet, sign a transaction, or call a node. It is
deterministic arithmetic over recorded opportunities. That makes it testable,
reproducible, and safe to run on a laptop.

---

## 2. The ledger

Every opportunity becomes one record, appended to
`data/paper/ledger.jsonl` (JSON Lines, one trade per line, never mutated).

| Field | Meaning |
| --- | --- |
| `trade_id` | UUID, assigned at write |
| `recorded_at` | UTC ISO-8601 timestamp |
| `strategy` | e.g. `liquidation`, `arbitrage`, `scalp` |
| `symbol` | Asset being acted on |
| `notional` | Position size in quote units |
| `expected_profit` | What the model predicted |
| `realized_profit` | What the simulation produced |
| `gas_cost` | Gas that would have been paid |
| `status` | `simulated`, `failed`, or `skipped` |
| `note` | Free text, e.g. rejection reason |
| `net_profit` | Derived: `realized_profit - gas_cost` |

Rules enforced in code:

- Money is `Decimal`, never `float`. No rounding drift.
- Negative amounts are rejected.
- Unknown statuses are rejected.
- A corrupt line raises with file and line number; it is never silently skipped.
- `failed` trades are excluded from P&L but counted in the failure ratio.

### Why `expected_profit` is recorded separately

The gap between expected and realized is your model error. If expected is
always 3x realized, the scanner is lying to you. Track it from day one.

---

## 3. Derived metrics

Computed on demand from the ledger, never stored:

| Metric | Definition |
| --- | --- |
| `total_trades` | Count of `simulated` trades |
| `failed_trades` | Count of `failed` trades |
| `wins` / `losses` | Net profit > 0 / <= 0 |
| `win_rate` | wins / total_trades |
| `gross_net_profit` | Sum of net profit across simulated trades |
| `gas_paid` | Sum of gas across simulated trades |
| `max_drawdown` | Largest peak-to-trough decline of cumulative net profit |
| `failed_ratio` | failed / all records |
| `days_covered` | Span between first and last record |
| `strategies` | Distinct strategy names |

---

## 4. The graduation gate

`python main.py paper gate` evaluates seven criteria. Defaults:

| Criterion | Default | Comparison |
| --- | --- | --- |
| Days of paper trading | 14 | >= |
| Executed paper trades | 100 | >= |
| Win rate | 0.55 | >= |
| Net profit after gas | > 0 | > |
| Max drawdown | 0.15 | <= |
| Failed-trade ratio | 0.10 | <= |
| Distinct strategies tested | 1 | >= |

All seven must pass. There is no override flag, by design. If you want to
change a threshold, change `GateCriteria` and commit the change — so there is
a record of you moving your own goalposts.

### What a PASS means

A PASS means: **eligible for human review.** It does not authorize live
trading. The next steps after a pass are:

1. Read the ledger. Look at the worst 10 trades, not the average.
2. Check expected vs. realized profit drift.
3. Run shadow mode (Phase 5) for 7 days.
4. Only then consider a minimal-size live test.

### What a FAIL means

A FAIL is not a judgement about you. It is a to-do list. The gate prints
exactly which criteria fail and by how much:

```
[FAIL] Days of paper trading: 6 (>= 14)
[FAIL] Max drawdown: 0.31 (<= 0.15)
```

That is the whole point. "Am I ready?" becomes "which number is short?"

---

## 5. Daily workflow

```bash
# 1. Run the scanner (Phase 2), which appends simulated trades
python main.py scan --paper

# 2. Check where you stand
python main.py paper metrics

# 3. Ask the gate
python main.py paper gate

# 4. Record a manual trade while testing
python main.py paper add \
  --strategy liquidation --symbol WETH \
  --notional 1000 --expected 14 --realized 10 --gas 2.1
```

---

## 6. Anti-patterns this spec forbids

- **Hand-picking winning trades.** The scanner must write every opportunity it
  sees, including rejections. A ledger of only wins is a lie.
- **Editing past records.** Append-only. If a record was wrong, append a
  correcting `skipped` entry with a note.
- **Changing thresholds mid-run.** Set criteria before the run starts.
- **Declaring live because the gate is "close enough."** No.
- **Running live with real keys to "test."** Testnet or fork first.

---

## 7. Honest limits

Paper results are optimistic. Real execution adds:

- MEV competition (someone else liquidates first)
- Gas spikes during volatility, exactly when opportunities appear
- Slippage on thin DEX liquidity
- Failed transactions that still cost gas
- RPC latency and reorgs

The gate is a floor, not a guarantee. Shadow mode exists to measure the gap
between paper and reality before money is at risk.
