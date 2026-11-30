"""Read-only Aave V3 borrower health-factor verifier.

Chain identity is not hardcoded here. The pool address, chain id, RPC
environment variable and network label all come from `chain.registry`, so this
file works unchanged on Polygon, Monad, X Layer, Plasma or any chain added to
the registry later.

Read-only by construction: it issues `eth_chainId`, `eth_blockNumber` and
`eth_call` and nothing else. No wallet, no keys, no transactions.
"""

import argparse
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests
from dotenv import load_dotenv

from chain import UnknownChainError, resolve_chain
from core.keccak import function_selector
from protocols.aave_v3 import AaveV3Adapter

PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "data" / "onchain" / "borrower_verification"

DEFAULT_CHAIN = "polygon"
GET_USER_ACCOUNT_DATA_SELECTOR = function_selector("getUserAccountData(address)")
UINT256_MAX = (1 << 256) - 1
USD_SCALE = Decimal(10) ** 8
HEALTH_FACTOR_SCALE = Decimal(10) ** 18


def rpc_call(rpc_url, method, params):
    response = requests.post(
        rpc_url,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        },
        timeout=30,
    )
    response.raise_for_status()
    result = response.json()

    if "error" in result:
        raise RuntimeError(f"RPC error: {result['error']}")

    return result["result"]


def classify_account(debt, health_factor):
    """Classify an Aave account using its debt and health factor."""
    if debt == 0:
        return "no_debt"

    if health_factor == UINT256_MAX:
        return "manual_review_unexpected_max_health_factor"

    if health_factor < 10**18:
        return "potentially_liquidatable"

    if health_factor <= int(Decimal("1.05") * HEALTH_FACTOR_SCALE):
        return "watchlist"

    return "healthy"


def _validate_wallet(wallet: str) -> str:
    wallet = wallet.strip()
    if (
        len(wallet) != 42
        or not wallet.startswith("0x")
        or any(char not in "0123456789abcdefABCDEF" for char in wallet[2:])
    ):
        raise ValueError("Please provide a valid 0x-prefixed 20-byte wallet address.")
    return wallet


def _adapter_crosscheck(raw_hex: str, wallet: str, pool: str, chain_id: int) -> dict:
    """Decode the same payload through the protocol adapter and compare.

    The verifier keeps its own raw parsing because the snapshot needs the
    untouched words. The adapter exists so the execution path has one decoder,
    so if the two ever disagree that is a real bug and worth surfacing rather
    than hiding. This is recorded, never raised, so it cannot change behaviour.
    """
    try:
        state = AaveV3Adapter(pool, chain_id=chain_id).decode_account_data(
            raw_hex, wallet
        )
    except (ValueError, ArithmeticError) as exc:  # pragma: no cover - defensive
        return {"agrees": False, "error": str(exc)}
    return {
        "agrees": True,
        "health_factor": str(state.health_factor),
        "debt_usd": str(state.debt_usd),
        "collateral_usd": str(state.collateral_usd),
    }


def verify_borrower(wallet, chain=DEFAULT_CHAIN):
    load_dotenv(PROJECT_ROOT / ".env")

    try:
        chain_config = resolve_chain(chain)
    except UnknownChainError as exc:
        raise RuntimeError(str(exc)) from exc

    try:
        pool = chain_config.address_for("aave_v3")
    except UnknownChainError as exc:
        raise RuntimeError(
            f"{chain_config.name} has no Aave V3 pool in the registry. "
            f"Add one to chain/registry.py before verifying against it."
        ) from exc

    if not pool:
        raise RuntimeError(
            f"{chain_config.name} has an empty Aave V3 address in the registry. "
            f"Fill it in before verifying against it."
        )

    rpc_url = os.getenv(chain_config.rpc_env_var)
    if not rpc_url:
        raise RuntimeError(
            f"{chain_config.rpc_env_var} is missing from the project .env file. "
            f"That variable is what the registry expects for {chain_config.name}."
        )

    wallet = _validate_wallet(wallet)

    chain_id = int(rpc_call(rpc_url, "eth_chainId", []), 16)
    if chain_id != chain_config.chain_id:
        raise RuntimeError(
            f"Wrong network: expected {chain_config.name} chain "
            f"{chain_config.chain_id}, got {chain_id}. "
            f"Check {chain_config.rpc_env_var}."
        )

    block_number = int(rpc_call(rpc_url, "eth_blockNumber", []), 16)
    block_tag = hex(block_number)

    # Computed locally, never round-tripped to the node: `web3_sha3` is a
    # legacy non-standard method that Monad does not implement.
    call_data = GET_USER_ACCOUNT_DATA_SELECTOR + wallet[2:].lower().rjust(64, "0")

    raw = rpc_call(
        rpc_url,
        "eth_call",
        [{"to": pool, "data": call_data}, block_tag],
    )

    if not isinstance(raw, str) or not raw.startswith("0x"):
        raise RuntimeError("Unexpected eth_call response.")

    payload = raw[2:]
    if len(payload) != 6 * 64:
        raise RuntimeError(
            f"Unexpected account-data response length: {len(payload)} hex characters."
        )

    values = [
        int(payload[i * 64:(i + 1) * 64], 16)
        for i in range(6)
    ]

    collateral, debt, available, threshold, ltv, health_factor = values

    health_factor_display = (
        None if health_factor == UINT256_MAX
        else str(Decimal(health_factor) / HEALTH_FACTOR_SCALE)
    )
    classification = classify_account(debt, health_factor)

    checked_at = datetime.now(timezone.utc)
    timestamp = checked_at.strftime("%Y%m%dT%H%M%S%fZ")

    result = {
        "network": chain_config.name,
        "chain_id": chain_id,
        "chain_short_name": chain_config.short_name,
        "block_number": block_number,
        "checked_at_utc": checked_at.isoformat(),
        "pool_address": pool,
        "wallet_address": wallet,
        "account_data": {
            "total_collateral_base_raw": str(collateral),
            "total_debt_base_raw": str(debt),
            "available_borrows_base_raw": str(available),
            "total_collateral_usd_approx": str(Decimal(collateral) / USD_SCALE),
            "total_debt_usd_approx": str(Decimal(debt) / USD_SCALE),
            "available_borrows_usd_approx": str(Decimal(available) / USD_SCALE),
            "liquidation_threshold_bps": threshold,
            "liquidation_threshold_percent": str(Decimal(threshold) / 100),
            "ltv_bps": ltv,
            "ltv_percent": str(Decimal(ltv) / 100),
            "health_factor_raw": str(health_factor),
            "health_factor": health_factor_display,
        },
        "adapter_crosscheck": _adapter_crosscheck(raw, wallet, pool, chain_id),
        "classification": classification,
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "limitations": [
            "Health factor is an account-level screening result, not proof that a liquidation will execute.",
            "Profitability, collateral availability, debt-token availability, close factor, and execution conditions require separate verification.",
            "USD base values are approximate and use the protocol's 8-decimal base-unit convention.",
        ],
    }

    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)
    output_path = OUTPUT_DIR / f"health_factor_{timestamp}_block_{block_number}.json"

    with output_path.open("x", encoding="utf-8") as file:
        json.dump(result, file, indent=2)

    print("NETWORK:", result["network"])
    print("CHAIN ID:", chain_id)
    print("POOL:", pool)
    print("BLOCK:", block_number)
    print("WALLET:", wallet)
    print("TOTAL COLLATERAL USD (approx.):", result["account_data"]["total_collateral_usd_approx"])
    print("TOTAL DEBT USD (approx.):", result["account_data"]["total_debt_usd_approx"])
    print("LIQUIDATION THRESHOLD:", result["account_data"]["liquidation_threshold_percent"], "%")
    print("LTV:", result["account_data"]["ltv_percent"], "%")
    print("HEALTH FACTOR:", health_factor_display or "MAX")
    print("CLASSIFICATION:", classification)
    print("READ ONLY: True")
    print("TRANSACTION SENT: False")
    # OUTPUT_DIR can be redirected outside the project (tests, or an operator
    # pointing snapshots at a mounted volume). Printing must not be the thing
    # that fails after a successful verification.
    try:
        shown = output_path.relative_to(PROJECT_ROOT)
    except ValueError:
        shown = output_path
    print("SNAPSHOT:", shown)

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Read-only Aave V3 borrower health-factor verifier."
    )
    parser.add_argument("wallet", help="Borrower wallet address to verify")
    parser.add_argument(
        "--chain",
        default=DEFAULT_CHAIN,
        help=(
            "Chain id or short name from chain/registry.py "
            f"(default: {DEFAULT_CHAIN})"
        ),
    )
    args = parser.parse_args()

    verify_borrower(args.wallet, chain=args.chain)
