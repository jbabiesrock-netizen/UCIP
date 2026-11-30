"""Liquidation scan pipeline: discover -> verify -> score -> persist.

The pipeline is split so the expensive/networked parts are injectable. That
keeps the whole thing testable offline: you can hand `run_scan` a list of
already-verified accounts and it will score, rank, and persist them without
touching the network.

Read-only. No wallet, no keys, no transactions.
"""

from __future__ import annotations

import json
from datetime import datetime, timezone
from pathlib import Path
from typing import Callable, Iterable

from chain import UnknownChainError, resolve_chain
from engines.liquidation.scoring import (
    LiquidationConfig,
    LiquidationOpportunity,
    rank,
    score_position,
)

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OPPORTUNITY_DIR = PROJECT_ROOT / "data" / "onchain" / "opportunities"
DEFAULT_CHAIN = "polygon"


def _utc_stamp() -> str:
    return datetime.now(timezone.utc).strftime("%Y%m%dT%H%M%S%fZ")


def account_from_verification(snapshot: dict) -> dict:
    """Normalise a health-factor verification snapshot into scan inputs."""
    data = snapshot.get("account_data") or {}
    return {
        "wallet": snapshot.get("wallet_address", ""),
        "health_factor": data.get("health_factor", "0"),
        "debt_usd": data.get("total_debt_usd_approx", "0"),
        "collateral_usd": data.get("total_collateral_usd_approx", "0"),
        "block_number": snapshot.get("block_number"),
    }


def scan_accounts(
    accounts: Iterable[dict],
    config: LiquidationConfig | None = None,
) -> list[LiquidationOpportunity]:
    """Score a batch of normalised accounts and return them ranked."""
    config = config or LiquidationConfig()
    scored = []
    for account in accounts:
        wallet = account.get("wallet") or ""
        if not wallet:
            raise ValueError("account is missing a wallet address")
        scored.append(
            score_position(
                wallet=wallet,
                health_factor=account.get("health_factor", "0"),
                debt_usd=account.get("debt_usd", "0"),
                collateral_usd=account.get("collateral_usd", "0"),
                config=config,
            )
        )
    return rank(scored)


def _resolve_chain_or_raise(chain):
    try:
        return resolve_chain(chain)
    except UnknownChainError as exc:
        raise ValueError(str(exc)) from exc


def build_report(
    opportunities: list[LiquidationOpportunity],
    *,
    block_number: int | None = None,
    source: str = "injected",
    chain=DEFAULT_CHAIN,
) -> dict:
    liquidatable = [o for o in opportunities if o.liquidatable]
    profitable = [o for o in opportunities if o.profitable]
    chain_config = _resolve_chain_or_raise(chain)

    return {
        "report_type": "liquidation_opportunity_scan",
        "generated_at": datetime.now(timezone.utc).isoformat(),
        "network": chain_config.name,
        "chain_id": chain_config.chain_id,
        "chain_short_name": chain_config.short_name,
        "block_number": block_number,
        "source": source,
        "counts": {
            "accounts_scanned": len(opportunities),
            "liquidatable": len(liquidatable),
            "profitable": len(profitable),
        },
        "totals": {
            "potential_net_profit_usd": str(
                sum((o.net_profit_usd for o in profitable), start=0)
            ),
            "potential_repay_usd": str(
                sum((o.repay_usd for o in profitable), start=0)
            ),
        },
        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "transaction_sent": False,
            "execution_enabled": False,
        },
        "opportunities": [o.to_dict() for o in opportunities],
    }


def save_report(report: dict, directory: Path | None = None) -> Path:
    directory = Path(directory or OPPORTUNITY_DIR)
    directory.mkdir(parents=True, exist_ok=True)
    block = report.get("block_number") or "noblock"
    path = directory / f"opportunities_{_utc_stamp()}_block_{block}.json"
    path.write_text(json.dumps(report, indent=2), encoding="utf-8")
    return path


def run_scan(
    accounts: Iterable[dict],
    *,
    config: LiquidationConfig | None = None,
    block_number: int | None = None,
    directory: Path | None = None,
    persist: bool = True,
    source: str = "injected",
    chain=DEFAULT_CHAIN,
) -> tuple[dict, Path | None]:
    """Score accounts, build a report, and optionally persist it."""
    opportunities = scan_accounts(accounts, config=config)
    report = build_report(
        opportunities,
        block_number=block_number,
        source=source,
        chain=chain,
    )
    path = save_report(report, directory) if persist else None
    return report, path


def load_verification_snapshots(directory: Path | None = None) -> list[dict]:
    """Load local health-factor snapshots as scan inputs (offline mode)."""
    directory = Path(directory or PROJECT_ROOT / "data" / "onchain" / "borrower_verification")
    if not directory.exists():
        return []
    snapshots = []
    for path in sorted(directory.glob("*.json")):
        try:
            snapshots.append(json.loads(path.read_text(encoding="utf-8")))
        except (json.JSONDecodeError, OSError):
            continue
    return snapshots


def scan_from_local_snapshots(
    *,
    config: LiquidationConfig | None = None,
    persist: bool = True,
    directory: Path | None = None,
    snapshots_dir: Path | None = None,
    chain=DEFAULT_CHAIN,
) -> tuple[dict, Path | None]:
    """Offline scan using committed snapshots (real, or a labelled fixture).

    If the snapshots were produced by the verifier they carry a `chain_id`, so
    the report describes the chain the data actually came from rather than the
    default. That keeps an old Polygon snapshot from being mislabelled as
    Monad after a registry change.
    """
    snapshots = load_verification_snapshots(snapshots_dir)
    accounts = [account_from_verification(s) for s in snapshots]
    block = next(
        (s.get("block_number") for s in snapshots if s.get("block_number")),
        None,
    )
    snapshot_chain = next(
        (s.get("chain_id") for s in snapshots if s.get("chain_id")),
        None,
    )
    return run_scan(
        accounts,
        config=config,
        block_number=block,
        directory=directory,
        persist=persist,
        source="local_snapshots",
        chain=snapshot_chain or chain,
    )
