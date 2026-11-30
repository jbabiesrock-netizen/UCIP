"""Read-only summary of Polygon Aave reserve intelligence."""

VALID_STATUSES = {
    "UNCAPPED",
    "WITHIN_CONFIGURED_CAP",
    "ABOVE_CONFIGURED_CAP",
}


def _identity(reserve):
    symbol = reserve.get("symbol")
    address = reserve.get("underlying_token_address")

    if not isinstance(symbol, str) or not symbol:
        raise ValueError("Reserve has an invalid symbol.")

    if not isinstance(address, str):
        raise ValueError("Reserve has an invalid address.")

    address = address.lower()

    if (
        len(address) != 42
        or not address.startswith("0x")
        or any(c not in "0123456789abcdef" for c in address[2:])
    ):
        raise ValueError(f"Invalid reserve address: {address}")

    return {
        "symbol": symbol,
        "address": address,
    }


def _validate_status(value, label):
    if value not in VALID_STATUSES:
        raise ValueError(f"Invalid {label} capacity status: {value!r}")


def summarize_reserve(reserve):
    identity = _identity(reserve)

    capacity = reserve.get("capacity")
    pressure = reserve.get("pressure")

    if not isinstance(capacity, dict) or not isinstance(pressure, dict):
        raise ValueError("Reserve is missing capacity or pressure data.")

    supply = capacity.get("supply_capacity")
    borrowing = capacity.get("borrow_capacity")

    if not isinstance(supply, dict) or not isinstance(borrowing, dict):
        raise ValueError("Reserve has incomplete capacity measurements.")

    supply_status = supply.get("status")
    borrowing_status = borrowing.get("status")

    _validate_status(supply_status, "supply")
    _validate_status(borrowing_status, "borrowing")

    pressure_supply = pressure.get("supply")
    pressure_borrowing = pressure.get("borrowing")

    if not isinstance(pressure_supply, dict):
        raise ValueError("Missing supply pressure assessment.")

    if not isinstance(pressure_borrowing, dict):
        raise ValueError("Missing borrowing pressure assessment.")

    supply_allowed = pressure_supply.get(
        "new_activity_allowed_by_configuration"
    )
    borrowing_allowed = pressure_borrowing.get(
        "new_activity_allowed_by_configuration"
    )

    same_block = pressure_supply.get("same_source_block")

    if not isinstance(supply_allowed, bool):
        raise ValueError("Invalid supply permission.")

    if not isinstance(borrowing_allowed, bool):
        raise ValueError("Invalid borrowing permission.")

    if not isinstance(same_block, bool):
        raise ValueError("Invalid source-block alignment value.")

    if pressure_borrowing.get("same_source_block") != same_block:
        raise ValueError("Supply and borrowing block alignment disagree.")

    categories = []

    if (
        supply_status == "WITHIN_CONFIGURED_CAP"
        and borrowing_status == "WITHIN_CONFIGURED_CAP"
    ):
        categories.append("WITHIN_CONFIGURED_CAPS")

    if (
        supply_status == "ABOVE_CONFIGURED_CAP"
        or borrowing_status == "ABOVE_CONFIGURED_CAP"
    ):
        categories.append("ABOVE_CONFIGURED_CAPS")

    if (
        supply_status == "UNCAPPED"
        or borrowing_status == "UNCAPPED"
    ):
        categories.append("UNCAPPED")

    if not supply_allowed or not borrowing_allowed:
        categories.append("RESTRICTED_ACTIVITY")

    if not same_block:
        categories.append("HISTORICAL_COMPARISON_ONLY")

    return {
        **identity,
        "configuration": reserve.get("configuration"),
        "capacity": capacity,
        "pressure": pressure,
        "categories": categories,
        "supply_capacity_status": supply_status,
        "borrowing_capacity_status": borrowing_status,
        "new_supply_allowed_by_configuration": supply_allowed,
        "new_borrowing_allowed_by_configuration": borrowing_allowed,
        "same_source_block": same_block,
        "ranking_eligible": (
            pressure_supply.get("ranking_eligible") is True
            or pressure_borrowing.get("ranking_eligible") is True
        ),
    }


def build_reserve_summary(report):
    if not isinstance(report, dict):
        raise ValueError("Report must be a dictionary.")

    if report.get("chain_id") != 137:
        raise ValueError("Expected Polygon mainnet report.")

    if report.get("report_type") != "read_only_unified_reserve_intelligence":
        raise ValueError("Unexpected report type.")

    safety = report.get("safety")

    if not isinstance(safety, dict):
        raise ValueError("Missing report safety metadata.")

    required_false = (
        "wallet_used",
        "private_keys_used",
        "network_requests_made",
        "transaction_sent",
        "execution_eligibility_determined",
    )

    if safety.get("read_only") is not True:
        raise ValueError("Report is not marked read-only.")

    for field in required_false:
        if safety.get(field) is not False:
            raise ValueError(f"Unexpected safety value: {field}")

    reserves = report.get("reserves")

    if not isinstance(reserves, list) or not reserves:
        raise ValueError("Report contains no reserve records.")

    if len(reserves) != report.get("reserve_count"):
        raise ValueError("Reserve count does not match report.")

    summaries = [summarize_reserve(item) for item in reserves]

    addresses = [item["address"] for item in summaries]

    if len(addresses) != len(set(addresses)):
        raise ValueError("Duplicate reserve addresses in report.")

    category_names = (
        "WITHIN_CONFIGURED_CAPS",
        "ABOVE_CONFIGURED_CAPS",
        "UNCAPPED",
        "RESTRICTED_ACTIVITY",
        "HISTORICAL_COMPARISON_ONLY",
    )

    categories = {}

    for name in category_names:
        members = [
            {
                "symbol": reserve["symbol"],
                "address": reserve["address"],
            }
            for reserve in summaries
            if name in reserve["categories"]
        ]

        categories[name] = {
            "count": len(members),
            "reserves": members,
        }

    data_quality = report.get("data_quality", {})

    if not isinstance(data_quality, dict):
        raise ValueError("Invalid data-quality metadata.")

    return {
        "report_type": "polygon_aave_reserve_intelligence_summary",
        "network": report.get("network"),
        "chain_id": 137,
        "pool_address": report.get("pool_address"),
        "reserve_count": len(summaries),
        "source_snapshots": report.get("source_snapshots"),
        "data_quality": data_quality,
        "categories": categories,
        "reserves": summaries,
        "ranking": {
            "ranking_performed": False,
            "ranking_eligible_reserve_count": sum(
                item["ranking_eligible"] for item in summaries
            ),
            "reason": (
                "No opportunity ranking is performed by this summary. "
                "Historical comparisons with different source blocks "
                "are not treated as simultaneous conditions."
            ),
        },
        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "network_requests_made": False,
            "transaction_sent": False,
            "execution_eligibility_determined": False,
        },
    }
