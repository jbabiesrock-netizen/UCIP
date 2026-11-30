import json
from pathlib import Path

from analytics.polygon_aave_reserve_capacity import (
    classify_reserve as classify_capacity,
)
from analytics.polygon_aave_reserve_eligibility import (
    classify_reserve as classify_eligibility,
)
from analytics.polygon_aave_pressure import classify_pressure


PROJECT_ROOT = Path(__file__).resolve().parents[1]
DATA_DIR = PROJECT_ROOT / "data" / "onchain"

DEFAULT_CONFIGURATION = (
    DATA_DIR
    / "polygon_aave_configuration_20261117T040424456891Z_block_97455196.json"
)

DEFAULT_UTILIZATION = (
    DATA_DIR
    / "polygon_aave_utilization_20261117T042726627395Z_block_97456110.json"
)


def load_snapshot(path):
    path = Path(path)

    if not path.exists():
        raise FileNotFoundError(f"Snapshot not found: {path}")

    with path.open("r", encoding="utf-8") as file:
        snapshot = json.load(file)

    if not isinstance(snapshot, dict):
        raise ValueError(f"Invalid snapshot object: {path.name}")

    return snapshot


def validate_snapshot(snapshot, label):
    if snapshot.get("chain_id") != 137:
        raise ValueError(f"{label}: expected Polygon chain ID 137.")

    if snapshot.get("read_only") is not True:
        raise ValueError(f"{label}: snapshot is not marked read-only.")

    if snapshot.get("wallet_used") is not False:
        raise ValueError(f"{label}: unexpected wallet usage.")

    if snapshot.get("transaction_sent") is not False:
        raise ValueError(f"{label}: unexpected transaction status.")

    if not snapshot.get("pool_address"):
        raise ValueError(f"{label}: missing pool address.")

    if not snapshot.get("block_hash"):
        raise ValueError(f"{label}: missing block hash.")

    if not isinstance(snapshot.get("block_number"), int):
        raise ValueError(f"{label}: invalid block number.")

    reserves = snapshot.get("reserves")

    if not isinstance(reserves, list) or not reserves:
        raise ValueError(f"{label}: missing reserve records.")

    if len(reserves) != snapshot.get("reserve_count"):
        raise ValueError(f"{label}: reserve count mismatch.")

    return reserves


def reserve_address(reserve, address_key):
    address = reserve.get(address_key)

    if not isinstance(address, str):
        raise ValueError("Reserve has a missing or invalid token address.")

    address = address.lower()

    if (
        len(address) != 42
        or not address.startswith("0x")
        or any(char not in "0123456789abcdef" for char in address[2:])
    ):
        raise ValueError(f"Invalid reserve token address: {address}")

    return address


def index_reserves(reserves, address_key, label):
    indexed = {}

    for reserve in reserves:
        address = reserve_address(reserve, address_key)

        if address in indexed:
            raise ValueError(
                f"{label}: duplicate reserve address: {address}"
            )

        indexed[address] = reserve

    return indexed


def build_unified_report(configuration_path, utilization_path):
    configuration = load_snapshot(configuration_path)
    utilization = load_snapshot(utilization_path)

    configuration_reserves = validate_snapshot(
        configuration, "Configuration"
    )
    utilization_reserves = validate_snapshot(
        utilization, "Utilization"
    )

    if configuration["pool_address"].lower() != utilization["pool_address"].lower():
        raise ValueError("Snapshots refer to different Aave pools.")

    configuration_index = index_reserves(
        configuration_reserves, "address", "Configuration"
    )
    utilization_index = index_reserves(
        utilization_reserves, "underlying_token_address", "Utilization"
    )

    if configuration_index.keys() != utilization_index.keys():
        raise ValueError(
            "Configuration and utilization reserve inventories do not match."
        )

    configuration_block = configuration["block_number"]
    utilization_block = utilization["block_number"]

    configuration_hash = configuration["block_hash"].lower()
    utilization_hash = utilization["block_hash"].lower()

    configuration_consistent = (
        configuration_block == configuration.get("block_number")
        and bool(configuration_hash)
    )

    utilization_consistent = (
        utilization_block == utilization.get("block_number")
        and bool(utilization_hash)
    )

    reserves = []

    for address, config_reserve in configuration_index.items():
        utilization_reserve = utilization_index[address]

        if config_reserve["symbol"] != utilization_reserve["symbol"]:
            raise ValueError(
                f"Symbol mismatch for reserve address {address}."
            )

        if int(config_reserve["configuration"]["decimals"]) != int(
            utilization_reserve["decimals"]
        ):
            raise ValueError(
                f"Decimal mismatch for reserve address {address}."
            )

        capacity_result = classify_capacity(utilization_reserve)
        same_block = (
            configuration_block == utilization_block
            and configuration_hash == utilization_hash
        )

        reserves.append({
            "symbol": config_reserve["symbol"],
            "underlying_token_address": address,
            "configuration": classify_eligibility(config_reserve),
            "capacity": capacity_result,
            "pressure": classify_pressure(
                capacity_result,
                capacity_result["reserve_status"],
                capacity_result["permissions"],
                same_block,
            ),
            "source_blocks": {
                "configuration": configuration_block,
                "utilization": utilization_block,
            },
            "same_block": same_block,
        })

    same_block = (
        configuration_block == utilization_block
        and configuration_hash == utilization_hash
    )

    return {
        "project": "Unified Crypto Intelligence Platform",
        "report_type": "read_only_unified_reserve_intelligence",
        "network": "Polygon Mainnet",
        "chain_id": 137,
        "pool_address": configuration["pool_address"],
        "reserve_count": len(reserves),
        "source_snapshots": {
            "configuration": {
                "file": Path(configuration_path).name,
                "block_number": configuration_block,
                "block_hash": configuration_hash,
            },
            "utilization": {
                "file": Path(utilization_path).name,
                "block_number": utilization_block,
                "block_hash": utilization_hash,
            },
        },
        "data_quality": {
            "configuration_snapshot_validated": True,
            "utilization_snapshot_validated": True,
            "reserve_addresses_matched": True,
            "configuration_block_consistent": configuration_consistent,
            "utilization_block_consistent": utilization_consistent,
            "all_datasets_same_block": same_block,
            "historical_comparison_warning": not same_block,
        },
        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "network_requests_made": False,
            "transaction_sent": False,
            "execution_eligibility_determined": False,
        },
        "interpretation": (
            "Reserve configuration and capacity are separate research "
            "measurements. Different source blocks must not be interpreted "
            "as one simultaneous market state. This report does not establish "
            "borrower liquidation eligibility or permission to transact."
        ),
        "reserves": reserves,
    }
