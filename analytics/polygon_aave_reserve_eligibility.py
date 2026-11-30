import json
from datetime import datetime, timezone
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DATA_DIR = ROOT / "data" / "onchain"

SOURCE = (
    DATA_DIR
    / "polygon_aave_configuration_20261117T040424456891Z_block_97455196.json"
)


def classify_reserve(reserve):
    config = reserve["configuration"]

    active = config["active"]
    frozen = config["frozen"]
    paused = config["paused"]
    ltv = config["ltv_bps"]
    threshold = config["liquidation_threshold_bps"]
    bonus = config["liquidation_bonus_bps"]
    borrowing = config["borrowing_enabled"]

    review_flags = []

    if not active:
        review_flags.append("reserve_inactive")

    if frozen:
        review_flags.append("frozen_new_supply_and_borrow_restrictions")

    if paused:
        review_flags.append("reserve_paused_protocol_review_required")

    if ltv == 0:
        review_flags.append("zero_ltv_no_new_borrowing_power")

    if threshold == 0:
        review_flags.append("zero_liquidation_threshold")

    if 0 < threshold <= 100:
        review_flags.append("very_low_liquidation_threshold_review")

    if bonus < 10000:
        review_flags.append("zero_or_below_100_percent_liquidation_bonus")

    new_supply_allowed_by_configuration = (
        active and not frozen and not paused
    )

    new_borrow_allowed_by_configuration = (
        active and not frozen and not paused and borrowing
    )

    if not active or paused:
        collateral_status = "restricted_manual_review"
    elif threshold == 0:
        collateral_status = "no_collateral_capacity_by_threshold"
    else:
        collateral_status = "potential_existing_collateral"

    if bonus < 10000:
        bonus_status = "manual_review"
    else:
        bonus_status = "positive_liquidation_bonus_configured"

    return {
        "symbol": reserve["symbol"],
        "address": reserve["address"],
        "decimals": config["decimals"],

        "reserve_status": {
            "active": active,
            "frozen": frozen,
            "paused": paused,
        },

        "new_supply": {
            "allowed_by_configuration": new_supply_allowed_by_configuration,
        },

        "new_borrowing": {
            "allowed_by_configuration": new_borrow_allowed_by_configuration,
            "borrowing_enabled": borrowing,
        },

        "collateral": {
            "configuration_status": collateral_status,
            "ltv_bps": ltv,
            "liquidation_threshold_bps": threshold,
            "can_support_new_borrowing": ltv > 0,
            "potential_existing_collateral": (
                active and not paused and threshold > 0
            ),
        },

        "debt": {
            "existing_debt": "requires_live_user_position_verification",
            "borrowing_enabled_for_new_debt": borrowing,
        },

        "liquidation": {
            "bonus_bps": bonus,
            "bonus_status": bonus_status,
            "execution_eligibility": "not_determined",
            "requires_live_borrower_and_protocol_validation": True,
        },

        "review_flags": review_flags,
    }


def main():
    if not SOURCE.exists():
        raise FileNotFoundError(f"Snapshot not found: {SOURCE}")

    snapshot = json.loads(SOURCE.read_text())

    if snapshot["chain_id"] != 137:
        raise ValueError("Expected Polygon mainnet (chain ID 137).")

    reserves = snapshot["reserves"]

    if len(reserves) != snapshot["reserve_count"]:
        raise ValueError("Reserve count does not match snapshot metadata.")

    addresses = [r["address"].lower() for r in reserves]

    if len(addresses) != len(set(addresses)):
        raise ValueError("Duplicate reserve addresses detected.")

    results = [classify_reserve(r) for r in reserves]

    output = {
        "project": "Unified Crypto Intelligence Platform",
        "dataset": "polygon_aave_reserve_eligibility",
        "network": "polygon",
        "chain_id": 137,
        "pool_address": snapshot["pool_address"],
        "source_block_number": snapshot["block_number"],
        "source_block_hash": snapshot["block_hash"],
        "source_snapshot": SOURCE.name,
        "reserve_count": len(results),
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "classification_scope": (
            "Configuration screening only; not proof of borrower "
            "liquidation eligibility or execution permission."
        ),
        "reserves": results,
    }

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    destination = DATA_DIR / (
        f"polygon_aave_eligibility_{timestamp}"
        f"_block_{snapshot['block_number']}.json"
    )

    with destination.open("x") as file:
        json.dump(output, file, indent=2)

    print("\nAAVE RESERVE ELIGIBILITY")
    print("=" * 65)

    for item in results:
        collateral = item["collateral"]["configuration_status"]
        borrowing = item["new_borrowing"]["allowed_by_configuration"]

        print(
            f"{item['symbol']:<10} "
            f"collateral={collateral:<38} "
            f"new_borrow={borrowing}"
        )

    print("\nReserves classified:", len(results))
    print("Source block:", snapshot["block_number"])
    print("Read only:", output["read_only"])
    print("Wallet used:", output["wallet_used"])
    print("Transaction sent:", output["transaction_sent"])
    print("Output:", destination.relative_to(ROOT))


if __name__ == "__main__":
    main()
