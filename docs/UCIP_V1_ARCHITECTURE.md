# UCIP v1.0 — From Signal Giver to Executor

**Status:** design proposal
**Baseline audited:** `jbabiesrock-netizen/UCIP` @ `61c1bc6`, v0.5.0, 212 tests green
**Author:** architecture review, 2026-11-30

---

## 1. What I actually found

I cloned the repo, installed the dependencies, ran the suite, and ran the CLI. This is
not an assessment based on the README — the numbers below came from executing the code.

```
212 passed in 0.42s
python main.py status  ->  Liquidation Execution: DISABLED
                            Transactions Enabled: False
```

That is a working, tested, honest codebase. Out of everything in your two-year trail of
archives, this is the one artifact with a green suite, a real CLI, and — most
importantly — a *refusal* built into the startup path. `Platform.validate_config()`
raises if `liquidation.execution_enabled` is true. The system cannot accidentally go
live. That is the single most valuable property you have, and it is worth more than any
strategy logic in the repo.

The structure is clean: `analytics/` for reserve intelligence, `engines/liquidation/`
for the discover → verify → score → persist pipeline, `paper/` for the ledger and gate,
`signals/` for candlestick detection, `dashboard/` for a read-only UI. Money is
`Decimal` everywhere. Floats are rejected at the boundary. Reports carry
`read_only: true`, `wallet_used: false`, `transaction_sent: false` and are written to
block-numbered, timestamped files so two different market states can never be silently
compared as one.

There is one gap that matters more than the rest, and I want to name it before anything
else: **the platform is Polygon-only, Aave-only, and polling-only.** `POOL` is a
hardcoded Polygon Aave V3 address, `CHAIN_ID = 137` is asserted in the verifier,
`build_report()` writes `"network": "Polygon Mainnet"` as a literal, and discovery runs
through a single Graph subgraph. Every one of those is a decision you will have to
unpick to go multi-chain, and unpicking them is the first real work of v1.0.

---

## 2. The thing in your codebase that is genuinely rare

Most liquidation bots are a loop that finds an underwater account and fires a
transaction. Yours does something almost nobody does: it refuses to believe itself.

The `scan --paper` → `paper observe` → `paper metrics` loop is the best idea in this
repository. A scan writes a **prediction** with status `pending`. Nothing is credited.
A later observation re-reads the same wallet at a **strictly later block** and records
`confirmed`, `missed`, or `expired`. Only a confirmed prediction becomes a trade, and it
is credited at the profit *observed then*, never the profit hoped for. A missed
prediction still costs you the modelled gas, because in reality a submitted attempt that
fails still burns gas. An observation from the same block as the prediction is refused
outright, because it would let every prediction confirm itself.

The fixture in `data/samples/paper_loop/` proves the discipline works: the scan claims
$3,599, reality delivers $2,000, and the dashboard prints the $1,599 over-claim in a
callout at the top of the page rather than burying it.

That mechanism is your actual competitive advantage, and it is the thing that must
survive the transition to execution. Most people who lose money doing this lose it
because they confuse a prediction with a result. You have already built the machinery
that prevents that confusion. The entire v1.0 design below is an extension of it, not a
replacement.

---

## 3. The chain decision — and a correction

You asked for "non-mainnet, maybe hyper." I need to separate two things that share a
name, because one of them is a hard no and the other is a reasonable yes.

### 3.1 HyperCore is not available to you for liquidations

HyperCore is the Hyperliquid L1 — the perpetuals and spot exchange. Its liquidations are
executed by the protocol's own liquidator and the HLP vault. There is no permissionless
liquidation entrypoint for an external bot to call. If "hyper" means HyperCore perps,
then **you cannot run a liquidation bot there**, full stop. What you *can* do on
HyperCore is arbitrage and funding-rate carry: perp/spot basis, cross-venue funding
differential, and the HyperCore ↔ HyperEVM price gap. Those are real strategies, but
they are order-book strategies, not smart-contract strategies, and they need the
Hyperliquid API rather than an EVM executor.

### 3.2 HyperEVM is a real venue, but a thin one

HyperEVM (chain 999) is the smart-contract chain. Liquidations there are genuinely
permissionless, and HyperLend — an Aave V3 fork with roughly $347M TVL — **does support
flash loans**. Felix (CDP / stability pool) and Morpho on HyperEVM do not expose flash
loans, so HyperLend is your only flash-funded liquidation venue there. Gas is around a
cent. Competition is thin, which is attractive.

But thin competition is a symptom of thin liquidity, and thin liquidity is a problem for
you specifically. Fewer borrowers means fewer liquidatable positions. A smaller oracle
set means a higher chance of a bad price triggering a liquidation that is not really
there. And HYPE-denominated gas adds a basis risk your accounting does not currently
model.

### 3.3 Revised recommendation: Monad as primary (Base rejected as "too major")

The first version of this document recommended Base. That recommendation is withdrawn.
Base is the second-most-contested liquidation venue in the industry, and building there
means competing directly against firms with co-located sequencer access. The point of
moving off Polygon was never to move to a *bigger* fight.

The hard constraint on any candidate is not TVL — it is **borrowed** TVL, because
liquidations are generated by debt, not by deposits. A chain with $500M supplied and
$20M borrowed produces almost no liquidation flow. A chain with $200M supplied and
$176M borrowed is a coiled spring.

Measured against that, using DefiLlama chain-level figures:

| | Monad | X Layer | Plasma | Ink | Base | Polygon (current) |
|---|---|---|---|---|---|---|
| Aave V3 supplied | $223.9M | $146.4M | $335.3M | — (Tydro $455.6M) | $437.5M | $105.1M |
| Aave V3 **borrowed** | **$176.0M** | $80.2M | $414.5M\* | — | $313.7M | $51.6M |
| Native Aave (no adapter work) | yes | yes | yes | no, fork | yes | yes |
| Flash loan venue | Aave 5bps | Aave 5bps | Aave 5bps | Tydro 5bps | Aave + Balancer 0bps | Aave + Balancer 0bps |
| Block time | 0.4s | 1.0s | ~1s | 1.0s | 2.0s | 2.0s |
| Public mempool | **no (local mempools)** | no (sequencer) | no | no (sequencer) | no (sequencer) | **yes** |
| Competing searchers | low | very low | low but rising fast | very low | very high | medium |
| Lending protocols on chain | 14 | 7 | 8 | 4 | 74 | 54 |

\* Plasma's borrowed figure exceeds supplied, which is either genuine recursive
leverage or a DefiLlama aggregation artefact. Do not trust it until it is read
directly from the pool contract.

**Monad is the recommendation.** Three reasons, in order of weight:

1. **It is native Aave V3, not a fork.** `AaveV3Adapter` and `health_factor_verifier.py`
   work against it with a pool-address and chain-id swap. No new adapter, no new
   decoding logic, no new liquidation-bonus assumptions. This is the single largest
   reduction in work available to you, and it matters more than any TVL number.
2. **The borrow depth already exceeds the chain you are on by 3.4x.** $176M borrowed
   versus Polygon's $51.6M, while carrying roughly a quarter of Base's borrow depth
   with a small fraction of the competition. That is the specific combination you asked
   for: real flow, not saturated.
3. **No global mempool.** Monad validators keep *local* mempools and RPC nodes forward
   transactions to the next three leaders. There is no public pool of pending
   transactions for a sniper to watch, so you cannot be front-run by someone who saw
   your calldata and outbid you. You can still lose a race on latency, but you are not
   in a gas auction. On Polygon, which has a public mempool, every liquidation you
   submit is visible before it lands — that is a structural disadvantage you are
   currently paying for without noticing.

**X Layer is the backup**, and it is a genuinely good one: native Aave V3, $80M
borrowed, an OKX-aligned chain with very few searchers. If Monad's RPC or tooling
frustrates you, X Layer is a registry entry away.

**Plasma and Ink are watchlist, not targets.** Plasma is stablecoin-first, so collateral
is largely correlated and bonuses are thin; Ink has real depth in Tydro but it is a fork,
which means adapter work and a different bonus schedule. Neither is wrong, both are
later.

**Rejected outright:** Sonic (Aave V3 live but only $2.6M supplied — no flow), Berachain
($8.8M in BEND), Katana, Stable, Morph. These are the chains that look attractive
precisely because nobody is there, and the reason nobody is there is that there is
nothing to liquidate. "Uncrowded" and "profitable" are inversely correlated, and the
uncrowded end of that curve is a desert, not an opportunity.

### 3.4 The structural point that matters more than the choice

Because `chain/registry.py` now exists, **the chain is a registry entry, not an
architecture decision.** Monad, X Layer, Plasma, Ink, Sonic, Base, Arbitrum and Polygon
are all already in it, with pool addresses, flash-loan sources, block times and mempool
flags. Switching primary venues is now a config change plus a test run, not a rewrite.

That has a consequence worth stating plainly: chain selection is no longer a reason to
delay anything. The de-hardcoding work (Phase A) and the shadow-mode work (Phase B) are
chain-agnostic — they make the same code correct on every venue at once. The failure
mode to avoid is that "researching twenty million chains" becomes the next form of
restarting. Pick Monad, prove the executor on it in shadow mode, and let the registry
absorb the others later.

---

## 4. What "the same level of precautions" means when capital is at risk

Your current precautions are about **epistemic honesty**: don't call a prediction a
result, don't compare different blocks, don't hand-pick winners. Those stay. But
execution introduces a completely different failure surface, and the precautions have to
grow to cover it. Here is the honest list of what can now go wrong that could not before.

**A bad estimate now costs money, not just a wrong number.** Off-chain you compute
`net = bonus − slippage − gas`. On-chain, if the swap returns less than you modelled,
you still pay gas and you may still take the position at a loss. The fix is not a better
estimate — it is an **on-chain profit assertion**: the executor measures the vault's
balance delta across the whole transaction and reverts if it is below `minProfit`. A
wrong estimate then costs only gas, never capital. This is the single most important
guard in the entire system and it belongs in Solidity, not Python, because Python can be
wrong and Solidity reverting is atomic.

**Gas is no longer a constant.** `LiquidationConfig` currently hardcodes
`gas_cost_usd = 0.50`. On an L2 the real cost is
`gasUsed × (baseFee + priorityFee) + l1DataFee`, and the L1 data fee component is easy
to forget and can dominate on a calldata-heavy liquidation. A gas manager has to
forecast the next block's base fee, pick a priority fee, add the L1 data fee, and
**refuse the trade if gas exceeds a fraction of expected profit**. Gas spikes precisely
when opportunities appear, so this is not a theoretical concern.

**Nonces can get stuck.** One wallet, serialised submissions, and a replacement path
that resubmits the same nonce at a higher fee. Without this, one dropped transaction
blocks every subsequent one and the bot silently stops working while appearing healthy.

**Reentrancy and callback validation.** A flash-loan receiver is called back by the
pool mid-transaction. If `executeOperation` does not check `msg.sender == pool` and
`initiator == address(this)`, anyone can call it and drain the approval. If the callback
dispatches to an arbitrary target supplied in calldata, the contract becomes a
general-purpose proxy for an attacker. The callback must dispatch only to whitelisted
modules.

**The gas vault is a honeypot.** Keep gas budget and profit in separate contracts. Sweep
profit to cold storage on a schedule. Cap per-transaction gas spend on-chain so a
compromised off-chain bot cannot empty the vault.

**You will be beaten to trades, often.** On a liquid L2, the top liquidation is usually
taken within one or two blocks. Your win rate on *attempts* will be far below your win
rate on *detections*. The ledger has to record both, or the gate will lie to you.

So the precaution set expands from "be honest about predictions" to "be honest about
predictions **and** make every failure mode cost gas instead of capital." The design
below is built around that single principle.

---

## 5. Architecture

The rule is: **nothing in the existing read-only layer is rewritten.** It becomes one
input to a new execution pipeline. The signal engine and the scanner keep producing
claims; a new layer decides whether a claim is worth turning into a transaction, and a
third layer makes a bad decision cheap.

```
                        ┌─────────────────────────────┐
   existing, unchanged  │  signals/  analytics/       │
                        │  engines/liquidation/       │
                        │  (claims: "this is worth X")│
                        └──────────────┬──────────────┘
                                       │ Opportunity
                        ┌──────────────▼──────────────┐
   NEW                  │  chain/  protocols/         │  adapters, not literals
                        │  registry + ProtocolAdapter │
                        └──────────────┬──────────────┘
                                       │
                        ┌──────────────▼──────────────┐
   NEW                  │  execution/                 │
                        │  simulator → builder →      │
                        │  gas → nonce → submitter    │
                        │  guards (caps, kill switch) │
                        └──────────────┬──────────────┘
                                       │ signed tx
                        ┌──────────────▼──────────────┐
   NEW                  │  contracts/                 │
                        │  UCIPExecutor               │
                        │  FlashLoanReceiver          │
                        │  LiquidationModule          │
                        │  ArbitrageModule            │
                        │  GasVault + Guardrails      │
                        └──────────────┬──────────────┘
                                       │ receipt
                        ┌──────────────▼──────────────┐
   EXTENDED             │  paper/ + shadow/           │
                        │  prediction → observation   │
                        │  → settlement → gate        │
                        └─────────────────────────────┘
```

### 5.1 `chain/` — kill the literals

A registry keyed by chain id, and a thin adapter per chain. Everything currently
hardcoded — pool address, chain id assertion, network label, explorer, native symbol,
block time — moves here. `health_factor_verifier.py` stops containing
`EXPECTED_CHAIN_ID = 137` and asks the registry instead.

### 5.2 `protocols/` — one interface, many venues

The `scoring.py` logic is currently Aave-shaped: `close_factor_for()` hardcodes the
50%/100% rule at HF 0.95. That rule is correct for Aave V3 and wrong for HyperLend's
isolated pools and wrong for Morpho, which has no close factor at all. So scoring moves
behind an interface:

```python
class ProtocolAdapter(ABC):
    def list_borrowers(self) -> Iterable[Address]: ...
    def get_account(self, wallet) -> AccountState: ...   # hf, debt, collateral, per-asset
    def liquidation_params(self, market) -> LiquidationParams:  # bonus, close factor, thresholds
    def is_liquidatable(self, state) -> bool: ...
    def build_liquidation(self, state, repay_amount) -> Calldata: ...
    def flash_loan_source(self) -> Address | None: ...
```

`AaveV3Adapter`, `HyperLendAdapter`, `MorphoAdapter` implement it. `scoring.py` becomes
protocol-agnostic: it takes `LiquidationParams` instead of assuming Aave's constants.
This is the change that makes "maybe hyper" a config line instead of a fork.

### 5.3 `execution/` — the pipeline

Five stages, each independently testable, each able to abort:

1. **simulator** — the gate. Every candidate transaction is `eth_call`'d (or
   `debug_traceCall`'d) against the pending block *immediately before submission*. If it
   reverts, it is dropped and logged with the revert reason. This is non-negotiable and
   it catches the majority of real-world failures before they cost anything.
2. **builder** — assembles calldata from the protocol adapter. No string concatenation
   of function selectors by hand; use the ABI.
3. **gas** — base-fee forecast, priority fee, L1 data fee, and a hard refusal when
   `gas_cost > gas_ceiling_pct × expected_profit`.
4. **nonce** — serialised per wallet, with stuck-transaction replacement.
5. **submitter** — direct RPC on L2s (no public mempool to hide from), with retry and
   receipt confirmation.

### 5.4 `shadow/` — the bridge that already exists in your roadmap

Your Phase 5 is exactly right and I want to make it precise. Shadow mode runs the whole
pipeline against live state, builds the real transaction, simulates it, and **sends
nothing**. It records what *would* have happened: would it have reverted, what profit
would the simulation have returned, what gas would it have cost. Then it compares those
numbers against what the paper layer assumed.

The output is a divergence table. If simulated profit is consistently 40% below paper
profit, your slippage model is wrong and you must not go live. If the simulation reverts
30% of the time, your detector is producing garbage. Seven days of low divergence is a
far better green light than any amount of confidence.

This is the piece that turns "I think it will work" into "I measured that it would have
worked, 200 times, and here is the distribution."

---

## 6. The contract suite

Five contracts, deliberately small. Small contracts are auditable; clever ones are not.

**`UCIPExecutor`** — the only entrypoint. `onlyOwner` where the owner is a hardware
wallet or multisig, never a hot key. `paused` defaults to **true**; the bot must
explicitly unpause, and unpausing is a separate transaction a human sends. It holds no
funds. It validates: protocol whitelisted, asset whitelisted, deadline not passed, and —
critically — measures its own balance delta and reverts if below `minProfit`.

**`FlashLoanReceiver`** — implements `IFlashLoanSimpleReceiver`. `executeOperation`
checks `msg.sender == pool` and `initiator == address(this)`, approves repayment, and
dispatches to a **whitelisted module address** only. It never takes a call target from
calldata.

**`LiquidationModule`** — calls `pool.liquidationCall(collateral, debt, user, amount,
receiveAToken=false)`, then swaps the seized collateral to the debt asset via a
whitelisted router with a `minOut` derived from the on-chain quote, not from Python.

**`ArbitrageModule`** — executes a fixed sequence of swaps across whitelisted pools with
a `minProfit` assertion. No arbitrary path from calldata.

**`GasVault` + `Guardrails`** — the vault holds only the gas budget. Guardrails are
on-chain caps: `maxPositionUsd`, `maxDailyLossUsd`, `maxGasPerTx`, `cooldownSeconds`.
Because they are on-chain, a compromised off-chain bot cannot exceed them. This is the
difference between "I hope the bot behaves" and "the bot is structurally unable to
misbehave beyond these numbers."

The invariant that matters, stated once: **every path through these contracts either
ends with more value in the vault than it started with, or reverts.** Everything else is
detail.

---

## 7. Liquidation versus arbitrage — where the edge actually is

I want to be blunt here because it will save you months.

**Start with liquidations.** A liquidation bonus is 5–10% of the repaid amount,
deterministic, and known before you act. You are competing on *speed and accuracy*, not
on finding a mispricing. That is a winnable game for a solo builder with a good detector
and a fast node.

**Be sceptical of simple DEX arbitrage.** Two-pool arbitrage on Base, Arbitrum or Monad is
extremely competitive. Professional searchers run colocated nodes with direct sequencer
access and have already closed most of the obvious gaps. For someone without that
infrastructure, naive DEX arb is frequently negative EV after gas. That does not mean
arbitrage is impossible — it means the edge is in places the pros do not bother with:
long-tail tokens with thin pools, newly listed assets, and cross-venue gaps that require
holding inventory rather than atomic flash loops. Those are harder to automate safely and
should come *after* liquidations are working.

**HyperEVM is where arbitrage is more interesting.** The HyperCore ↔ HyperEVM price gap
and the low competition on HyperLend liquidations are real opportunities precisely
because the ecosystem is young. That is the argument for HyperEVM as a satellite: not
that it is better, but that it is *less crowded*, and less crowded is worth a lot when
you are one person.

So the sequencing is: liquidations on Monad first, arbitrage second, satellite venues
third. Not because the satellites are bad, but because you should not learn to drive on
an icy road.

---

## 8. The extended graduation gate

Your current gate has seven criteria and no override flag, by design. I would keep all
seven and add four that only exist once execution is real:

| Criterion | Threshold | Why |
|---|---|---|
| Shadow days | ≥ 7 | time under live state, sending nothing |
| Simulation pass rate | ≥ 0.85 | the detector must produce executable txs |
| Profit divergence | ≤ 0.20 | simulated vs paper, or your model is lying |
| Gas forecast error | ≤ 0.25 | you cannot size trades if gas is a guess |
| Revert rate (live) | ≤ 0.05 | reverts are pure loss |
| Attempt win rate | ≥ 0.10 | you will lose most races; measure it honestly |

The attempt-win-rate criterion is the one most people omit and the one that matters most.
If you detect 200 opportunities and win 8, your win rate on *trades* is 100% and your win
rate on *attempts* is 4%. The gate must read the second number, or it will tell you a
comfortable lie. The ledger needs a new record type — `attempt` — that is written even
when the transaction never lands, so the denominator is real.

---

## 9. Risk register

| Risk | Likelihood | Impact | Mitigation |
|---|---|---|---|
| Bug in executor drains gas vault | low | high | on-chain caps, separate vault, sweep to cold storage |
| Bad off-chain estimate → loss | high | medium | on-chain `minProfit` assertion, revert = gas only |
| Gas spike eats bonus | high | medium | gas ceiling as % of profit, skip the trade |
| Beaten to every liquidation | very high | medium | measure attempt win rate; do not over-fit |
| Oracle manipulation triggers false liquidation | medium | high | per-protocol oracle whitelist, sanity bounds |
| Stuck nonce halts the bot | medium | medium | nonce manager with replacement |
| Reentrancy via callback | low | critical | `msg.sender`/`initiator` checks, module whitelist, reentrancy guard |
| Key compromise | low | critical | hardware wallet owner, hot key limited to gas vault |
| HyperEVM thin liquidity | high | medium | per-venue cap, satellite only |
| Scope creep → fork #198 | **very high** | **critical** | one branch, one gate, no new repos |

That last row is not a joke. The audit found `LiquidationBot.sol` copied 197 times across
seven trees. The technical risks are all manageable. The organisational one — starting
over instead of finishing — is the one that has actually cost you two years. The gate
exists to make finishing easier than restarting.

---

## 10. Migration plan

Each phase ends with a green suite and a commit. No phase begins before the previous one
is tagged.

**Phase A — de-hardcode (1–2 sessions).** Introduce `chain/` registry and
`protocols/` adapters. Move Polygon constants out of the verifier and scanner. Add
`AaveV3Adapter` bound to Monad, plus `HyperLendAdapter` as a *read-only* implementation. Suite stays green.
No behaviour change. This is pure refactor and it is the highest-leverage work in the
whole plan, because everything after it is a config line instead of a fork.

**Phase B — shadow mode (1 session).** Implement `execution/simulator.py` and
`shadow/runner.py`. Run the existing scanner against live Polygon state, build real
calldata, `eth_call` it, log the result, send nothing. Compare to paper. This requires
an RPC key but no private key, so it is still safe.

**Phase C — contracts on a fork (2 sessions).** Write the five contracts. Test with
Foundry against a **fork of live state** — `forge test --fork-url` — so the tests run
against real Aave/HyperLend bytecode, not mocks. Invariant test: the vault never ends a
transaction poorer than it started. Fuzz the `minProfit` and deadline bounds.

**Phase D — testnet (1 session).** Deploy to a testnet (Base Sepolia is already in the
registry; Monad testnet once its pool address is confirmed). Run the full
pipeline with a throwaway key and testnet tokens. Confirm the kill switch works, the
nonce manager recovers from a dropped tx, and the gas ceiling refuses a bad trade.

**Phase E — live, tiny (ongoing).** Deploy to Monad with a gas vault holding
perhaps $50–100. `maxPositionUsd` set low enough that a total loss is tuition, not
damage. Run for two weeks. Read the attempt win rate. Only then raise the caps.

**Phase F — satellite.** Add X Layer, then HyperEVM, each behind its own cap, using the
same executor. If
the abstraction in Phase A was done properly, this is a deployment, not a rewrite.

---

## 11. What to do this week

1. **Tag `v0.5.0` and stop touching the read-only layer.** It works. Leave it.
2. **Do Phase A.** The registry and the adapter interface are the whole ballgame. Every
   hour spent here saves a week later.
3. **Do Phase B before writing a single line of Solidity.** Shadow mode will tell you
   whether your detector produces executable transactions at all. If 60% of your
   candidates revert in simulation, you have a detector problem and no contract will fix
   it.
4. **Write one contract, not five.** `UCIPExecutor` with the `minProfit` assertion and
   the pause flag. Fork-test it. If that works, the rest is repetition.

And one thing not to do: **do not build the arbitrage module yet.** Liquidations first.
The bonus is deterministic and the competition is beatable. Arbitrage can wait until you
have a live liquidation loop that has actually made money.

---

## 12. Summary

You have a rare thing: a codebase that refuses to lie to you. The prediction loop, the
graduation gate, the Decimal discipline, the read-only default — these are the hard parts
and they are already done. What is missing is not cleverness, it is plumbing: a chain
abstraction, a protocol interface, a simulation gate, and five small contracts whose
worst failure mode is a wasted transaction rather than a drained wallet.

The plan is to keep the honesty layer exactly as it is, put a thin execution layer
underneath it, and let the gate decide when money is allowed to move. Monad as the primary
venue, X Layer and HyperEVM as satellites, HyperCore understood as out of scope for
liquidations.
Liquidations before arbitrage. One branch, one gate, no new repos.

That is how UCIP stops being a signal giver and becomes an executor — without becoming
the eighth fork.
