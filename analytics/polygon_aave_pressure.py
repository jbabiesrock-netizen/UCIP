"""Read-only interpretation of reserve capacity measurements."""

VALID_CAPACITY_STATUSES = {
    "UNCAPPED",
    "WITHIN_CONFIGURED_CAP",
    "ABOVE_CONFIGURED_CAP",
}


def _assess_activity(capacity, activity_allowed, same_block):
    if not isinstance(capacity, dict):
        raise ValueError("Capacity result must be a dictionary.")

    comparison_status = capacity.get("status")
    if comparison_status not in VALID_CAPACITY_STATUSES:
        raise ValueError(
            f"Missing or invalid capacity status: {comparison_status!r}"
        )

    if not isinstance(activity_allowed, bool):
        raise ValueError("Activity permission must be a boolean.")

    if not isinstance(same_block, bool):
        raise ValueError("same_block must be a boolean.")

    if not same_block:
        assessment_status = "HISTORICAL_COMPARISON_ONLY"
    elif not activity_allowed:
        assessment_status = "NEW_ACTIVITY_DISABLED"
    else:
        assessment_status = comparison_status

    return {
        "configured_cap_comparison": comparison_status,
        "new_activity_assessment": assessment_status,
        "new_activity_allowed_by_configuration": activity_allowed,
        "same_source_block": same_block,
        "ranking_eligible": (
            same_block
            and activity_allowed
            and comparison_status != "UNCAPPED"
        ),
    }


def classify_pressure(capacity_result, reserve_status, permissions, same_block):
    """Interpret supply and borrowing capacity without changing raw comparisons."""
    if not isinstance(reserve_status, dict):
        raise ValueError("Reserve status must be a dictionary.")

    if not isinstance(permissions, dict):
        raise ValueError("Permissions must be a dictionary.")

    supply_allowed = permissions.get(
        "new_supply_allowed_by_configuration"
    )
    borrowing_allowed = permissions.get(
        "new_borrowing_allowed_by_configuration"
    )

    supply = _assess_activity(
        capacity_result.get("supply_capacity"),
        supply_allowed,
        same_block,
    )
    borrowing = _assess_activity(
        capacity_result.get("borrow_capacity"),
        borrowing_allowed,
        same_block,
    )

    return {
        "symbol": capacity_result.get("symbol"),
        "underlying_token_address": capacity_result.get(
            "underlying_token_address"
        ),
        "supply": supply,
        "borrowing": borrowing,
        "interpretation": (
            "Configured-cap comparisons describe measured balances, not "
            "protocol violations. New-activity assessments depend on "
            "configuration permissions and source-block alignment. "
            "This report does not establish borrower liquidation eligibility "
            "or permission to transact."
        ),
    }
