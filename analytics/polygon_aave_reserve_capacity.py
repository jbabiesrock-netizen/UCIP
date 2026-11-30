import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "onchain"


def latest_utilization_snapshot():
    files = sorted(
        DATA_DIR.glob("polygon_aave_utilization_*_block_*.json")
    )

    if not files:
        raise RuntimeError("No utilization snapshot found.")

    return files[-1]


def classify_cap(balance_raw, cap_whole_tokens, decimals):
    balance = int(balance_raw)
    cap = int(cap_whole_tokens) * (10 ** int(decimals))

    if cap == 0:
        status = "UNCAPPED"
        remaining = None
        exceeded = False
    elif balance > cap:
        status = "ABOVE_CONFIGURED_CAP"
        remaining = 0
        exceeded = True
    else:
        status = "WITHIN_CONFIGURED_CAP"
        remaining = cap - balance
        exceeded = False

    return {
        "status": status,
        "balance_raw": str(balance),
        "configured_cap_whole_tokens": int(cap_whole_tokens),
        "configured_cap_raw": str(cap),
        "remaining_raw": (
            None if remaining is None else str(remaining)
        ),
        "exceeded": exceeded,
    }


def classify_reserve(reserve):
    symbol = reserve["symbol"]
    decimals = int(reserve["decimals"])

    supply = classify_cap(
        reserve["supplied_raw"],
        reserve["supply_cap_whole_tokens"],
        decimals,
    )

    borrowing = classify_cap(
        reserve["variable_debt_raw"],
        reserve["borrow_cap_whole_tokens"],
        decimals,
    )

    active = bool(reserve["active"])
    frozen = bool(reserve["frozen"])
    paused = bool(reserve["paused"])
    borrowing_enabled = bool(reserve["borrowing_enabled"])

    new_supply_allowed = active and not frozen and not paused

    new_borrowing_allowed = (
        active
        and not frozen
        and not paused
        and borrowing_enabled
    )

    flags = []

    if not active:
        flags.append("INACTIVE")

    if frozen:
        flags.append("FROZEN")

    if paused:
        flags.append("PAUSED")

    if not new_supply_allowed:
        flags.append("NEW_SUPPLY_DISABLED")

    if not new_borrowing_allowed:
        flags.append("NEW_BORROWING_DISABLED")

    if supply["status"] == "ABOVE_CONFIGURED_CAP":
        flags.append("SUPPLY_BALANCE_ABOVE_CONFIGURED_CAP")

    if borrowing["status"] == "ABOVE_CONFIGURED_CAP":
        flags.append("VARIABLE_DEBT_ABOVE_CONFIGURED_CAP")

    return {
        "symbol": symbol,
        "underlying_token_address": reserve[
            "underlying_token_address"
        ],
        "decimals": decimals,
        "supply_capacity": supply,
        "borrow_capacity": borrowing,
        "reserve_status": {
            "active": active,
            "frozen": frozen,
            "paused": paused,
            "borrowing_enabled": borrowing_enabled,
        },
        "permissions": {
            "new_supply_allowed_by_configuration": (
                new_supply_allowed
            ),
            "new_borrowing_allowed_by_configuration": (
                new_borrowing_allowed
            ),
        },
        "classification_flags": flags,
        "interpretation": (
            "Cap comparisons are balance measurements against "
            "configured caps. They do not establish protocol "
            "violations, borrower liquidation eligibility, or "
            "permission to transact."
        ),
    }


def main():
    source_file = latest_utilization_snapshot()
    source = json.loads(source_file.read_text())

    if source.get("chain_id") != 137:
        raise RuntimeError("Source snapshot is not Polygon mainnet.")

    if source.get("read_only") is not True:
        raise RuntimeError("Source snapshot is not marked read-only.")

    if source.get("transaction_sent") is not False:
        raise RuntimeError("Unexpected transaction status.")

    reserves = source.get("reserves", [])

    if len(reserves) != source.get("reserve_count"):
        raise RuntimeError("Reserve count does not match source.")

    if not reserves:
        raise RuntimeError("Source snapshot contains no reserves.")

    seen_addresses = set()
    results = []

    for reserve in reserves:
        address = reserve["underlying_token_address"].lower()

        if address in seen_addresses:
            raise RuntimeError(
                f"Duplicate underlying reserve address: {address}"
            )

        seen_addresses.add(address)

        # Verify the source snapshot's existing cap comparisons.
        supply = classify_cap(
            reserve["supplied_raw"],
            reserve["supply_cap_whole_tokens"],
            reserve["decimals"],
        )

        borrowing = classify_cap(
            reserve["variable_debt_raw"],
            reserve["borrow_cap_whole_tokens"],
            reserve["decimals"],
        )

        if supply["exceeded"] != reserve["supply_cap_exceeded"]:
            raise RuntimeError(
                f"{reserve['symbol']}: supply cap comparison mismatch."
            )

        if borrowing["exceeded"] != reserve["borrow_cap_exceeded"]:
            raise RuntimeError(
                f"{reserve['symbol']}: borrow cap comparison mismatch."
            )

        results.append(classify_reserve(reserve))

    snapshot = {
        "project": "Unified Crypto Intelligence Platform",
        "dataset": "Polygon Aave V3 reserve capacity classification",
        "network": "Polygon Mainnet",
        "chain_id": source["chain_id"],
        "pool_address": source["pool_address"],
        "block_number": source["block_number"],
        "block_hash": source["block_hash"],
        "block_timestamp_utc": source["block_timestamp_utc"],
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_utilization_snapshot": source_file.name,
        "reserve_count": len(results),
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "classification_method": (
            "Independent reserve status flags and integer cap "
            "comparisons using same-block source measurements."
        ),
        "reserves": results,
    }

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    output_file = DATA_DIR / (
        f"polygon_aave_capacity_{timestamp}_block_"
        f"{source['block_number']}.json"
    )

    with output_file.open("x") as file:
        json.dump(snapshot, file, indent=2)
        file.write("\n")

    print("\nRESERVE CAPACITY CLASSIFICATION")
    print("=" * 85)

    for reserve in results:
        print(
            f"{reserve['symbol']:<10} "
            f"supply={reserve['supply_capacity']['status']:<25} "
            f"borrow={reserve['borrow_capacity']['status']:<25} "
            f"new_borrow={reserve['permissions']['new_borrowing_allowed_by_configuration']}"
        )

    print("\nCapacity classification successfully saved.")
    print(f"Block: {source['block_number']}")
    print(f"Reserves: {len(results)}")
    print(f"Output: {output_file.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
