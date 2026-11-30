import json
import os
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
DATA_DIR = ROOT / "data" / "onchain"

POOL = "0x794a61358D6845594F94dc1DB02A252b5b4814aD"

GET_RESERVES_SELECTOR = "0xd1946dbc"
GET_RESERVE_DATA_SELECTOR = "0x35ea6a75"
TOTAL_SUPPLY_SELECTOR = "0x18160ddd"
BALANCE_OF_SELECTOR = "0x70a08231"

ZERO_ADDRESS = "0x" + "0" * 40
BPS = 10_000


def load_rpc_url():
    url = os.environ.get("POLYGON_RPC_URL")

    if not url and ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()
            if line.startswith("POLYGON_RPC_URL="):
                url = line.split("=", 1)[1].strip().strip("\"'")
                break

    if not url or not url.startswith("https://"):
        raise RuntimeError("Missing or invalid HTTPS Polygon RPC URL.")

    return url


def rpc(session, url, method, params):
    response = session.post(
        url,
        json={
            "jsonrpc": "2.0",
            "id": 1,
            "method": method,
            "params": params,
        },
        timeout=30,
    )
    response.raise_for_status()
    payload = response.json()

    if "error" in payload:
        raise RuntimeError(f"{method} RPC error: {payload['error']}")

    if "result" not in payload:
        raise RuntimeError(f"{method} returned no result.")

    return payload["result"]


def eth_call(session, url, address, data, block_tag):
    result = rpc(
        session,
        url,
        "eth_call",
        [{"to": address, "data": data}, block_tag],
    )

    if not isinstance(result, str) or not result.startswith("0x"):
        raise RuntimeError(f"Invalid eth_call response from {address}.")

    return result


def decode_words(data, expected_words):
    raw = data.removeprefix("0x")

    if len(raw) != expected_words * 64:
        raise ValueError(
            f"Expected {expected_words} ABI words, "
            f"received {len(raw) // 64}."
        )

    return [
        int(raw[i * 64:(i + 1) * 64], 16)
        for i in range(expected_words)
    ]


def decode_address_array(data):
    raw = data.removeprefix("0x")

    offset = int(raw[:64], 16) * 2
    count = int(raw[offset:offset + 64], 16)
    start = offset + 64

    if count == 0 or len(raw) < start + count * 64:
        raise ValueError("Invalid or empty reserve list.")

    addresses = []

    for i in range(count):
        word = raw[start + i * 64:start + (i + 1) * 64]

        if word[:24] != "0" * 24:
            raise ValueError("Invalid address padding.")

        addresses.append("0x" + word[24:].lower())

    return addresses


def decode_address(word):
    value = f"{word:064x}"

    if value[:24] != "0" * 24:
        raise ValueError("Invalid address padding.")

    address = "0x" + value[24:].lower()

    if address == ZERO_ADDRESS:
        raise ValueError("Unexpected zero token address.")

    return address


def extract(value, start, width):
    return (value >> start) & ((1 << width) - 1)


def decode_configuration(data):
    return {
        "decimals": extract(data, 48, 8),
        "active": bool(extract(data, 56, 1)),
        "frozen": bool(extract(data, 57, 1)),
        "borrowing_enabled": bool(extract(data, 58, 1)),
        "stable_borrowing_enabled": bool(extract(data, 59, 1)),
        "paused": bool(extract(data, 60, 1)),
        "borrow_cap_whole_tokens": extract(data, 80, 36),
        "supply_cap_whole_tokens": extract(data, 116, 36),
        "virtual_accounting_enabled": bool(extract(data, 252, 1)),
        "unused_high_bits": extract(data, 253, 3),
    }


def token_total_supply(session, url, token, block_tag):
    result = eth_call(
        session, url, token, TOTAL_SUPPLY_SELECTOR, block_tag
    )
    return decode_words(result, 1)[0]


def token_balance_of(session, url, token, account, block_tag):
    call_data = (
        BALANCE_OF_SELECTOR
        + account[2:].lower().zfill(64)
    )
    result = eth_call(session, url, token, call_data, block_tag)
    return decode_words(result, 1)[0]


def format_units(raw, decimals):
    return raw / (10 ** decimals)


def utilization_percent(used, cap):
    if cap == 0:
        return None
    return used / cap * 100


def main():
    DATA_DIR.mkdir(parents=True, exist_ok=True)

    inventory_files = sorted(
        DATA_DIR.glob("polygon_aave_reserves_*_block_*.json")
    )

    if not inventory_files:
        raise RuntimeError("No saved reserve inventory found.")

    inventory_file = inventory_files[-1]
    inventory = json.loads(inventory_file.read_text())

    if inventory.get("chain_id") != 137:
        raise RuntimeError("Inventory is not from Polygon mainnet.")

    if inventory.get("pool_address", "").lower() != POOL.lower():
        raise RuntimeError("Inventory Pool address does not match.")

    reserves = inventory.get("reserves", [])

    if len(reserves) != inventory.get("reserve_count"):
        raise RuntimeError("Inventory reserve count is inconsistent.")

    url = load_rpc_url()

    with requests.Session() as session:
        chain_id = int(rpc(session, url, "eth_chainId", []), 16)

        if chain_id != 137:
            raise RuntimeError(f"Wrong network: {chain_id}")

        block = rpc(
            session,
            url,
            "eth_getBlockByNumber",
            ["latest", False],
        )

        block_number = int(block["number"], 16)
        block_tag = hex(block_number)

        current_list = eth_call(
            session, url, POOL, GET_RESERVES_SELECTOR, block_tag
        )
        current_addresses = decode_address_array(current_list)

        inventory_addresses = [
            item["address"].lower() for item in reserves
        ]

        if current_addresses != inventory_addresses:
            raise RuntimeError(
                "Current reserve list differs from saved inventory. "
                "Refresh the inventory before continuing."
            )

        results = []
        a_token_addresses = set()
        variable_debt_addresses = set()

        for reserve in reserves:
            underlying = reserve["address"].lower()
            symbol = reserve["symbol"]
            decimals = reserve["decimals"]

            call_data = (
                GET_RESERVE_DATA_SELECTOR
                + underlying[2:].zfill(64)
            )

            response = eth_call(
                session, url, POOL, call_data, block_tag
            )
            words = decode_words(response, 15)

            config = decode_configuration(words[0])

            if config["unused_high_bits"] != 0:
                raise RuntimeError(
                    f"{symbol}: unexpected configuration bits."
                )

            if config["decimals"] != decimals:
                raise RuntimeError(
                    f"{symbol}: inventory/configuration decimals differ."
                )

            if config["stable_borrowing_enabled"]:
                raise RuntimeError(
                    f"{symbol}: stable borrowing is enabled at this "
                    "block. Review stable-debt token addresses before "
                    "calculating debt utilization."
                )

            a_token = decode_address(words[8])
            stable_debt_token = decode_address(words[9])
            variable_debt_token = decode_address(words[10])

            if a_token in a_token_addresses:
                raise RuntimeError(
                    f"Duplicate aToken address detected: {a_token}"
                )

            if variable_debt_token in variable_debt_addresses:
                raise RuntimeError(
                    "Duplicate variable debt token address detected: "
                    f"{variable_debt_token}"
                )

            a_token_addresses.add(a_token)
            variable_debt_addresses.add(variable_debt_token)

            # Stable debt is deliberately excluded because the
            # current configuration must have stable borrowing disabled.
            supplied_raw = token_total_supply(
                session, url, a_token, block_tag
            )

            variable_debt_raw = token_total_supply(
                session, url, variable_debt_token, block_tag
            )

            underlying_liquidity_raw = token_balance_of(
                session, url, underlying, a_token, block_tag
            )

            scale = 10 ** decimals

            supply_cap_raw = (
                config["supply_cap_whole_tokens"] * scale
            )
            borrow_cap_raw = (
                config["borrow_cap_whole_tokens"] * scale
            )

            supply_usage = utilization_percent(
                supplied_raw, supply_cap_raw
            )
            borrow_usage = utilization_percent(
                variable_debt_raw, borrow_cap_raw
            )

            result = {
                "symbol": symbol,
                "underlying_token_address": underlying,
                "decimals": decimals,
                "a_token_address": a_token,
                "stable_debt_token_address_recorded_only": (
                    stable_debt_token
                ),
                "variable_debt_token_address": variable_debt_token,
                "stable_borrowing_enabled": False,
                "supplied_raw": str(supplied_raw),
                "supplied_tokens": format_units(
                    supplied_raw, decimals
                ),
                "variable_debt_raw": str(variable_debt_raw),
                "variable_debt_tokens": format_units(
                    variable_debt_raw, decimals
                ),
                "underlying_liquidity_raw": str(
                    underlying_liquidity_raw
                ),
                "underlying_liquidity_tokens": format_units(
                    underlying_liquidity_raw, decimals
                ),
                "supply_cap_whole_tokens": (
                    config["supply_cap_whole_tokens"]
                ),
                "supply_cap_utilization_percent": supply_usage,
                "supply_cap_remaining_raw": (
                    None if supply_cap_raw == 0
                    else str(max(0, supply_cap_raw - supplied_raw))
                ),
                "supply_cap_exceeded": (
                    False if supply_cap_raw == 0
                    else supplied_raw > supply_cap_raw
                ),
                "borrow_cap_whole_tokens": (
                    config["borrow_cap_whole_tokens"]
                ),
                "borrow_cap_utilization_percent": borrow_usage,
                "borrow_cap_remaining_raw": (
                    None if borrow_cap_raw == 0
                    else str(max(0, borrow_cap_raw - variable_debt_raw))
                ),
                "borrow_cap_exceeded": (
                    False if borrow_cap_raw == 0
                    else variable_debt_raw > borrow_cap_raw
                ),
                "active": config["active"],
                "frozen": config["frozen"],
                "paused": config["paused"],
                "borrowing_enabled": config["borrowing_enabled"],
                "virtual_accounting_enabled": (
                    config["virtual_accounting_enabled"]
                ),
                "stable_debt_included": False,
                "data_notes": [
                    "All token calls use the same pinned block.",
                    "Underlying liquidity is the ERC20 balance held "
                    "by the aToken contract.",
                    "Supply and variable debt totals use token "
                    "totalSupply views.",
                    "Stable debt is excluded because stable "
                    "borrowing is disabled at this block.",
                    "A zero cap is treated as uncapped.",
                    "This is reserve-level capacity data, not "
                    "borrower-level liquidation eligibility.",
                ],
            }

            results.append(result)

            supply_text = (
                "uncapped" if supply_usage is None
                else f"{supply_usage:.2f}%"
            )
            borrow_text = (
                "uncapped" if borrow_usage is None
                else f"{borrow_usage:.2f}%"
            )

            print(
                f"{symbol:<10} "
                f"supply_used={supply_text:<12} "
                f"borrow_used={borrow_text:<12} "
                f"liquidity={result['underlying_liquidity_tokens']:.6f}"
            )

    snapshot = {
        "project": "Unified Crypto Intelligence Platform",
        "dataset": "Polygon Aave V3 reserve utilization",
        "network": "Polygon Mainnet",
        "chain_id": chain_id,
        "pool_address": POOL,
        "block_number": block_number,
        "block_hash": block["hash"],
        "block_timestamp_utc": datetime.fromtimestamp(
            int(block["timestamp"], 16), timezone.utc
        ).isoformat(),
        "captured_at_utc": datetime.now(timezone.utc).isoformat(),
        "source_inventory": inventory_file.name,
        "reserve_count": len(results),
        "read_only": True,
        "wallet_used": False,
        "transaction_sent": False,
        "stable_debt_included": False,
        "reserves": results,
    }

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    output_file = DATA_DIR / (
        f"polygon_aave_utilization_{timestamp}_block_{block_number}.json"
    )

    with output_file.open("x") as file:
        json.dump(snapshot, file, indent=2)
        file.write("\n")

    print("\nUtilization snapshot successfully saved.")
    print(f"Block: {block_number}")
    print(f"Reserves: {len(results)}")
    print(f"Output: {output_file.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
