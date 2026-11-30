import argparse
import json
import os
from datetime import datetime, timezone
from decimal import Decimal
from pathlib import Path

import requests
from dotenv import load_dotenv


PROJECT_ROOT = Path(__file__).resolve().parents[2]
OUTPUT_DIR = PROJECT_ROOT / "data" / "onchain" / "borrower_verification"

POOL = "0x794a61358D6845594F94dc1DB02A252b5b4814aD"
EXPECTED_CHAIN_ID = 137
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


def verify_borrower(wallet):
    load_dotenv(PROJECT_ROOT / ".env")

    rpc_url = os.getenv("POLYGON_RPC_URL")
    if not rpc_url:
        raise RuntimeError("POLYGON_RPC_URL is missing from the project .env file.")

    wallet = wallet.strip()

    if (
        len(wallet) != 42
        or not wallet.startswith("0x")
        or any(char not in "0123456789abcdefABCDEF" for char in wallet[2:])
    ):
        raise ValueError("Please provide a valid 0x-prefixed 20-byte wallet address.")

    chain_id = int(rpc_call(rpc_url, "eth_chainId", []), 16)
    if chain_id != EXPECTED_CHAIN_ID:
        raise RuntimeError(f"Wrong network: expected Polygon chain 137, got {chain_id}.")

    block_number = int(rpc_call(rpc_url, "eth_blockNumber", []), 16)
    block_tag = hex(block_number)

    signature = "getUserAccountData(address)"
    selector = rpc_call(
        rpc_url,
        "web3_sha3",
        ["0x" + signature.encode("ascii").hex()],
    )[:10]

    if len(selector) != 10:
        raise RuntimeError("Could not calculate the Pool function selector.")

    call_data = selector + wallet[2:].lower().rjust(64, "0")

    raw = rpc_call(
        rpc_url,
        "eth_call",
        [{"to": POOL, "data": call_data}, block_tag],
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
        "network": "Polygon",
        "chain_id": chain_id,
        "block_number": block_number,
        "checked_at_utc": checked_at.isoformat(),
        "pool_address": POOL,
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
    print("SNAPSHOT:", output_path.relative_to(PROJECT_ROOT))

    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(
        description="Read-only Polygon Aave borrower health-factor verifier."
    )
    parser.add_argument("wallet", help="Borrower wallet address to verify")
    args = parser.parse_args()

    verify_borrower(args.wallet)
