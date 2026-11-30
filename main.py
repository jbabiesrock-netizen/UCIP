"""UCIP command-line entrypoint.

Usage:
    python main.py status
    python main.py report [--json]
    python main.py dashboard
    python main.py paper add --strategy liquidation --symbol WETH \
        --notional 1000 --realized 10 --gas 2
    python main.py paper metrics
    python main.py paper gate
    python main.py verify 0xWalletAddress

Every command is read-only or local-simulation. Nothing here can sign a
transaction or connect a wallet.
"""

from __future__ import annotations

import argparse
import json
import sys
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parent
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from core.platform import Platform  # noqa: E402
from core.analytics import (  # noqa: E402
    DEFAULT_CONFIGURATION,
    DEFAULT_UTILIZATION,
    build_unified_report,
)
from analytics.polygon_aave_reserve_summary import build_reserve_summary  # noqa: E402
from paper.gate import GateCriteria, GraduationGate  # noqa: E402
from paper.ledger import PaperLedger  # noqa: E402

DEFAULT_LEDGER = PROJECT_ROOT / "data" / "paper" / "ledger.jsonl"
DEFAULT_PREDICTIONS = PROJECT_ROOT / "data" / "paper" / "predictions.jsonl"


def cmd_status(_args) -> int:
    Platform().print_status()
    return 0


def cmd_report(args) -> int:
    report = build_unified_report(DEFAULT_CONFIGURATION, DEFAULT_UTILIZATION)
    summary = build_reserve_summary(report)
    if args.json:
        print(json.dumps(summary, indent=2))
        return 0

    print("=" * 60)
    print("RESERVE INTELLIGENCE SUMMARY")
    print("=" * 60)
    print(f"Network: {summary['network']} (chain {summary['chain_id']})")
    print(f"Pool: {summary['pool_address']}")
    print(f"Reserves: {summary['reserve_count']}")
    print(f"Same source block: {summary['data_quality']['all_datasets_same_block']}")
    print("\nCategories")
    print("-" * 60)
    for name, payload in summary["categories"].items():
        print(f"{name}: {payload['count']}")
    return 0


def cmd_dashboard(_args) -> int:
    from dashboard.backend.server import main as serve

    serve()
    return 0


def cmd_paper(args) -> int:
    # These two subcommands have their own ledger arguments, so dispatch them
    # before the shared PaperLedger is constructed.
    if args.paper_command == "observe":
        return cmd_paper_observe(args)
    if args.paper_command == "predictions":
        return cmd_paper_predictions(args)

    ledger = PaperLedger(args.ledger)

    if args.paper_command == "add":
        trade = ledger.add(
            strategy=args.strategy,
            symbol=args.symbol,
            notional=args.notional,
            expected_profit=args.expected,
            realized_profit=args.realized,
            gas_cost=args.gas,
            status=args.status,
            note=args.note or "",
        )
        print(f"Recorded paper trade {trade.trade_id} (net {trade.net_profit})")
        return 0

    if args.paper_command == "metrics":
        print(json.dumps(ledger.metrics(), indent=2))
        return 0

    if args.paper_command == "pnl":
        from paper.pnl import build_pnl_payload

        payload = build_pnl_payload(
            ledger.trades(),
            predictions=_safe_prediction_stats(args.predictions),
        )
        if args.json:
            print(json.dumps(payload, indent=2))
            return 0
        print_pnl(payload)
        return 0

    if args.paper_command == "gate":
        criteria = GateCriteria(
            min_days=args.min_days,
            min_trades=args.min_trades,
            min_win_rate=args.min_win_rate,
            max_drawdown=args.max_drawdown,
            max_failed_ratio=args.max_failed_ratio,
        )
        result = GraduationGate(criteria).evaluate(ledger.metrics())
        print(result.summary())
        return 0 if result.passed else 1

    if args.paper_command == "reset":
        from paper.predictions import PredictionLedger

        ledger.reset()
        print(f"Ledger cleared: {ledger.path}")
        if args.keep_predictions:
            print("Predictions kept (--keep-predictions).")
        else:
            prediction_ledger = PredictionLedger(args.predictions)
            prediction_ledger.reset()
            print(f"Predictions cleared: {prediction_ledger.path}")
            print(
                "Both cleared together on purpose: leaving settled predictions "
                "behind would make a fresh ledger unable to re-settle them."
            )
        return 0

    return 2


def cmd_paper_observe(args) -> int:
    """Re-check pending predictions and settle them into the paper ledger.

    This is the step that turns a claim into evidence. Nothing is credited
    until a later look at the same wallet says the opportunity still existed.
    """
    from decimal import Decimal

    from engines.liquidation.scoring import LiquidationConfig
    from paper.predictions import PredictionLedger
    from paper.settlement import latest_accounts_by_wallet, settle_pending

    prediction_ledger = PredictionLedger(args.predictions)
    paper_ledger = PaperLedger(args.ledger)

    config = LiquidationConfig(
        min_net_profit_usd=Decimal(args.min_profit),
        max_position_usd=Decimal(args.max_position),
    )

    pending = prediction_ledger.pending()
    if not pending:
        print("No pending predictions. Run `python main.py scan --paper` first.")
        return 0

    if args.offline:
        accounts = latest_accounts_by_wallet(
            Path(args.snapshots_dir) if args.snapshots_dir else None
        )
        source = "local_snapshots"
    else:
        from engines.liquidation.health_factor_verifier import verify_borrower

        accounts = {}
        wallets = sorted({s.prediction.wallet for s in pending})
        print(f"Re-verifying {len(wallets)} wallet(s) against the chain...")
        for index, wallet in enumerate(wallets, start=1):
            try:
                snapshot = verify_borrower(wallet)
            except Exception as exc:  # noqa: BLE001 - one wallet must not abort
                print(f"  [{index}/{len(wallets)}] {wallet}: unreadable ({exc})")
                continue
            if snapshot:
                from engines.liquidation.scanner import account_from_verification

                accounts[wallet] = account_from_verification(snapshot)
        source = "rpc"

    summary = settle_pending(
        prediction_ledger,
        paper_ledger,
        accounts,
        config=config,
        charge_gas_on_miss=not args.no_gas_on_miss,
        dry_run=args.dry_run,
        require_newer_block=args.offline,
    )

    print()
    print("=" * 60)
    print("PREDICTION SETTLEMENT")
    print("=" * 60)
    print(f"Observation source: {source}")
    if summary["dry_run"]:
        print("DRY RUN - nothing was written")
    print(f"Pending considered: {summary['considered']}")
    print(f"  confirmed: {summary['confirmed']}")
    print(f"  missed:    {summary['missed']}")
    print(f"  expired:   {summary['expired']}")
    if summary["skipped_already_credited"]:
        print(f"  already credited (skipped): {summary['skipped_already_credited']}")
    if summary["skipped_stale"]:
        print(f"  stale snapshot (skipped):   {summary['skipped_stale']}")
    print(f"Trades written: {summary['trades_written']}")
    print(f"Realized gross (USD): {summary['realized_gross_usd']}")
    print(f"Net after gas (USD): {summary['net_usd']}")
    if summary["skipped_stale"]:
        print()
        print(
            "Stale snapshots were refused: an observation must come from a "
            "block after the prediction, or it proves nothing."
        )
    print()
    print("Run `python main.py paper metrics` to see the updated record.")
    return 0


def cmd_paper_predictions(args) -> int:
    """Show every prediction and how it resolved."""
    from paper.predictions import PredictionLedger

    ledger = PredictionLedger(args.predictions)
    states = ledger.states()
    stats = ledger.stats()

    if args.json:
        print(
            json.dumps(
                {"stats": stats, "predictions": [s.to_dict() for s in states]},
                indent=2,
            )
        )
        return 0

    print()
    print("=" * 60)
    print("PREDICTIONS")
    print("=" * 60)
    if not states:
        print("No predictions recorded yet.")
        print("Run `python main.py scan --paper` to record some.")
        return 0

    print(
        f"Total {stats['predictions']}  |  confirmed {stats['confirmed']}  "
        f"missed {stats['missed']}  expired {stats['expired']}  "
        f"pending {stats['pending']}"
    )
    if stats["resolved"]:
        print(
            f"Hit rate: {stats['hit_rate']:.1%} of resolved predictions "
            f"({stats['confirmed']}/{stats['resolved']})"
        )
    else:
        print("Hit rate: not yet measurable (nothing resolved)")
    print(
        f"Expected net (USD): {stats['expected_net_profit_usd']}  |  "
        f"Realized gross on confirmed (USD): {stats['realized_gross_usd']}"
    )
    print("-" * 60)
    print(f"{'WALLET':<14}{'HF':>10}{'EXPECTED':>12}{'STATUS':>12}  NOTE")
    for state in states[-args.limit:]:
        p = state.prediction
        note = state.observation.note if state.observation else ""
        if len(note) > 44:
            note = note[:41] + "..."
        print(
            f"{p.wallet[:12]:<14}{p.health_factor:>10}"
            f"{p.expected_net_profit_usd:>12}{state.status:>12}  {note}"
        )
    return 0


def _safe_prediction_stats(path) -> dict | None:
    """Prediction summary for the P&L view, or None if there is nothing yet.

    A missing or half-written prediction ledger must never stop the P&L
    page from rendering, so failures degrade to ``None`` rather than raise.
    """
    try:
        from paper.predictions import PredictionLedger

        stats = PredictionLedger(path).stats()
        return stats if stats.get("predictions") else None
    except Exception:  # noqa: BLE001 - a side ledger must not break P&L
        return None


def print_pnl(payload: dict) -> None:
    """Human-readable P&L block for the terminal."""
    summary = payload["summary"]
    drawdown = payload["drawdown"]

    print()
    print("=" * 60)
    print("PAPER P&L")
    print("=" * 60)
    if not summary["trades"]:
        print("No executed paper trades yet.")
        print("Run `python main.py scan --paper` then `python main.py paper observe`.")
        return

    print(f"Trades: {summary['trades']}  |  wins {summary['wins']}  losses {summary['losses']}")
    print(f"Win rate: {summary['win_rate']:.1%}")
    print(f"Realized (USD): {summary['realized_profit']}")
    print(f"Gas paid (USD): {summary['gas_paid']}")
    print(f"Net after gas (USD): {summary['net_profit']}")
    print(f"Expected by scans (USD): {summary['expected_profit']}")
    print(f"Over-claim (USD): {summary['overclaim']}")
    print(f"Average net per trade (USD): {summary['average_net']}")
    print(f"Best / worst (USD): {summary['best_trade']} / {summary['worst_trade']}")
    print(f"Max drawdown: {drawdown['max_drawdown']:.4%}")
    print(f"Days covered: {summary['days_covered']}")

    if payload["by_strategy"]:
        print("-" * 60)
        print(f"{'STRATEGY':<18}{'TRADES':>7}{'WIN%':>8}{'NET':>14}")
        for row in payload["by_strategy"]:
            print(
                f"{row['strategy']:<18}{row['trades']:>7}"
                f"{row['win_rate']:>7.0%}{row['net_profit']:>14}"
            )

    if payload["predictions"]:
        stats = payload["predictions"]
        print("-" * 60)
        print(
            f"Predictions: {stats['predictions']}  confirmed {stats['confirmed']}  "
            f"missed {stats['missed']}  pending {stats['pending']}"
        )
        if stats["resolved"]:
            print(f"Prediction hit rate: {stats['hit_rate']:.1%}")
    print()


def cmd_scan(args) -> int:
    """Discover -> verify -> score -> persist. Read-only at every step."""
    from decimal import Decimal

    from engines.liquidation.scanner import run_scan, scan_from_local_snapshots
    from engines.liquidation.scoring import LiquidationConfig

    config = LiquidationConfig(
        min_net_profit_usd=Decimal(args.min_profit),
        max_position_usd=Decimal(args.max_position),
    )

    if args.offline:
        report, path = scan_from_local_snapshots(
            config=config,
            persist=not args.no_persist,
            snapshots_dir=Path(args.snapshots_dir) if args.snapshots_dir else None,
            chain=args.chain,
        )
    else:
        from engines.liquidation.borrower_discovery import discover_borrowers
        from engines.liquidation.health_factor_verifier import verify_borrower

        # Borrower discovery still reads the Aave Polygon subgraph. Verifying
        # Monad wallets discovered from a Polygon subgraph would produce a
        # confidently wrong report, so refuse instead of guessing.
        if str(args.chain).strip().lower() not in ("polygon", "137"):
            print(
                f"Live discovery is Polygon-only (the Aave subgraph is the "
                f"Polygon one). Use --offline with snapshots for {args.chain}, "
                f"or verify individual wallets with "
                f"`python main.py verify <wallet> --chain {args.chain}`."
            )
            return 2

        print(f"Discovering borrowers (max {args.max_pages} pages)...")
        borrowers = discover_borrowers(max_pages=args.max_pages)
        wallets = list(borrowers.keys()) if isinstance(borrowers, dict) else []
        print(f"Discovered {len(wallets)} borrower candidates. Verifying...")

        accounts = []
        for index, wallet in enumerate(wallets, start=1):
            try:
                snapshot = verify_borrower(wallet, chain=args.chain)
            except Exception as exc:  # network/RPC failure on one wallet
                print(f"  [{index}/{len(wallets)}] {wallet}: skipped ({exc})")
                continue
            if snapshot:
                accounts.append(snapshot)
            if index % 25 == 0:
                print(f"  [{index}/{len(wallets)}] verified")

        report, path = run_scan(
            accounts,
            config=config,
            persist=not args.no_persist,
            source="graph+rpc",
            chain=args.chain,
        )

    counts = report["counts"]
    print()
    print("=" * 60)
    print("LIQUIDATION OPPORTUNITY SCAN")
    print("=" * 60)
    print(f"Source: {report['source']}   Block: {report['block_number']}")
    print(f"Accounts scored: {counts['accounts_scanned']}")
    print(f"Liquidatable: {counts['liquidatable']}")
    print(f"Profitable after costs: {counts['profitable']}")
    print(f"Total net profit (USD): {report['totals']['potential_net_profit_usd']}")
    print()
    for opportunity in report["opportunities"][:10]:
        if not opportunity.get("profitable"):
            continue
        print(
            f"  {opportunity['wallet'][:10]}...  HF {opportunity['health_factor']}  "
            f"net ${opportunity['net_profit_usd']}  score {opportunity['score']}"
        )
    if path:
        print(f"\nSaved: {path}")

    if args.paper:
        from paper.predictions import PredictionLedger
        from paper.settlement import record_predictions

        prediction_ledger = PredictionLedger(args.predictions)
        recorded = record_predictions(report, prediction_ledger)
        print()
        print("=" * 60)
        print("PAPER PREDICTIONS")
        print("=" * 60)
        if recorded:
            print(f"Recorded {len(recorded)} prediction(s) as PENDING.")
            print(
                "Nothing has been credited. These are claims, not results."
            )
            print(
                "Run `python main.py paper observe --offline` later to see "
                "what actually happened."
            )
        else:
            print("No profitable opportunities, so no predictions recorded.")
            print("That is the honest outcome - nothing to claim.")

    return 0


def cmd_signals(args) -> int:
    """Generate signals from a local OHLCV JSON file. No network."""
    from signals import Candle, generate_signals
    from signals.engine import SignalConfig

    source = Path(args.candles)
    if not source.exists():
        print(f"Candle file not found: {source}", file=sys.stderr)
        return 2

    raw = json.loads(source.read_text(encoding="utf-8"))
    if isinstance(raw, dict):
        raw = raw.get("candles", [])

    candles = [
        Candle(
            open=float(row["open"]),
            high=float(row["high"]),
            low=float(row["low"]),
            close=float(row["close"]),
            timestamp=row.get("timestamp"),
        )
        for row in raw
    ]

    config = SignalConfig(
        ema_period=args.ema_period,
        atr_period=args.atr_period,
        min_confidence=args.min_confidence,
        max_stop_pct=args.max_stop_pct,
    )
    signals = generate_signals(candles, config)

    if args.json:
        print(json.dumps([s.to_dict() for s in signals], indent=2))
        return 0

    print("=" * 60)
    print(f"SIGNALS — {source.name} ({len(candles)} candles)")
    print("=" * 60)
    if not signals:
        print("No qualifying signals. That is a valid result, not a failure.")
        return 0

    for signal in signals[-args.limit :]:
        print(
            f"[{signal.index}] {signal.action.upper():5} @ {signal.price}  "
            f"stop {signal.stop_loss}  target {signal.take_profit}  "
            f"R:R {signal.risk_reward:.2f}  conf {signal.confidence:.0%}"
        )
        print(f"      patterns: {', '.join(signal.patterns)}  trend: {signal.trend}")
    return 0


def cmd_verify(args) -> int:
    from engines.liquidation.health_factor_verifier import verify_borrower

    result = verify_borrower(args.wallet, chain=args.chain)
    print(json.dumps(result, indent=2, default=str))
    return 0


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="ucip",
        description="Unified Crypto Intelligence Platform (read-only research).",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    sub.add_parser("status", help="Show platform component and safety status")

    report = sub.add_parser("report", help="Build the local reserve intelligence report")
    report.add_argument("--json", action="store_true", help="Emit raw JSON")

    sub.add_parser("dashboard", help="Serve the local read-only dashboard")

    paper = sub.add_parser("paper", help="Paper-trading ledger and graduation gate")
    paper_sub = paper.add_subparsers(dest="paper_command", required=True)

    add = paper_sub.add_parser("add", help="Record a simulated trade")
    add.add_argument("--strategy", required=True)
    add.add_argument("--symbol", required=True)
    add.add_argument("--notional", required=True)
    add.add_argument("--expected", default="0")
    add.add_argument("--realized", required=True)
    add.add_argument("--gas", required=True)
    add.add_argument(
        "--status", default="simulated", choices=["simulated", "failed", "skipped"]
    )
    add.add_argument("--note", default="")
    add.add_argument("--ledger", default=str(DEFAULT_LEDGER))

    metrics = paper_sub.add_parser("metrics", help="Print ledger metrics")
    metrics.add_argument("--ledger", default=str(DEFAULT_LEDGER))

    gate = paper_sub.add_parser("gate", help="Evaluate the graduation gate")
    gate.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    gate.add_argument("--min-days", type=int, default=14)
    gate.add_argument("--min-trades", type=int, default=100)
    gate.add_argument("--min-win-rate", type=float, default=0.55)
    gate.add_argument("--max-drawdown", type=float, default=0.15)
    gate.add_argument("--max-failed-ratio", type=float, default=0.10)

    reset = paper_sub.add_parser("reset", help="Clear the paper ledger")
    reset.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    reset.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    reset.add_argument(
        "--keep-predictions",
        action="store_true",
        help="Clear only the trade ledger, leaving predictions intact",
    )

    observe = paper_sub.add_parser(
        "observe", help="Re-check pending predictions and settle them"
    )
    observe.add_argument(
        "--offline",
        action="store_true",
        help="Use local verification snapshots instead of the network",
    )
    observe.add_argument("--dry-run", action="store_true", help="Report without writing")
    observe.add_argument(
        "--no-gas-on-miss",
        action="store_true",
        help="Do not charge gas on a missed prediction",
    )
    observe.add_argument("--min-profit", default="5")
    observe.add_argument("--max-position", default="50000")
    observe.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    observe.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    observe.add_argument(
        "--snapshots-dir",
        default=None,
        help="Directory of verification snapshots for --offline",
    )

    preds = paper_sub.add_parser("predictions", help="Show recorded predictions")
    preds.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    preds.add_argument("--limit", type=int, default=20)
    preds.add_argument("--json", action="store_true")

    pnl = paper_sub.add_parser("pnl", help="Profit-and-loss view of the ledger")
    pnl.add_argument("--ledger", default=str(DEFAULT_LEDGER))
    pnl.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    pnl.add_argument("--json", action="store_true")

    verify = sub.add_parser("verify", help="Verify one borrower's health factor")
    verify.add_argument("wallet")
    verify.add_argument(
        "--chain",
        default="polygon",
        help="Chain id or short name from chain/registry.py (default: polygon)",
    )

    scan = sub.add_parser(
        "scan", help="Score liquidation opportunities (read-only)"
    )
    scan.add_argument(
        "--offline",
        action="store_true",
        help="Use committed verification snapshots instead of the network",
    )
    scan.add_argument("--max-pages", type=int, default=5)
    scan.add_argument("--min-profit", default="5", help="Min net profit in USD")
    scan.add_argument("--max-position", default="50000", help="Max position in USD")
    scan.add_argument("--no-persist", action="store_true")
    scan.add_argument(
        "--paper",
        action="store_true",
        help="Record profitable opportunities as pending paper predictions",
    )
    scan.add_argument("--predictions", default=str(DEFAULT_PREDICTIONS))
    scan.add_argument(
        "--snapshots-dir",
        default=None,
        help="Directory of verification snapshots for --offline",
    )
    scan.add_argument(
        "--chain",
        default="polygon",
        help="Chain id or short name from chain/registry.py (default: polygon)",
    )

    signals = sub.add_parser(
        "signals", help="Generate signals from a local OHLCV JSON file"
    )
    signals.add_argument("--candles", required=True, help="Path to OHLCV JSON")
    signals.add_argument("--ema-period", type=int, default=20)
    signals.add_argument("--atr-period", type=int, default=14)
    signals.add_argument("--min-confidence", type=float, default=0.5)
    signals.add_argument("--max-stop-pct", type=float, default=0.05)
    signals.add_argument("--limit", type=int, default=10)
    signals.add_argument("--json", action="store_true")

    return parser


def main(argv=None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)

    handlers = {
        "status": cmd_status,
        "report": cmd_report,
        "dashboard": cmd_dashboard,
        "paper": cmd_paper,
        "verify": cmd_verify,
        "scan": cmd_scan,
        "signals": cmd_signals,
    }
    return handlers[args.command](args)


if __name__ == "__main__":
    raise SystemExit(main())
