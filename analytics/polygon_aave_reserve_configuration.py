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

RAY = 10 ** 27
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
    return rpc(
        session,
        url,
        "eth_call",
        [{"to": address, "data": data}, block_tag],
    )


def decode_words(data, expected_words):
    raw = data.removeprefix("0x")

    if len(raw) != expected_words * 64:
        raise ValueError(
            f"Expected {expected_words} ABI words, got {len(raw) // 64}."
        )

    return [
        int(raw[i * 64:(i + 1) * 64], 16)
        for i in range(expected_words)
    ]


def decode_address_array(data):
    raw = data.removeprefix("0x")

    if len(raw) < 128:
        raise ValueError("Reserve-list response too short.")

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
        raise ValueError("Invalid address in reserve data.")

    address = "0x" + value[24:]

    if address == "0x" + "0" * 40:
        raise ValueError("Unexpected zero token address.")

    return address


def extract(value, start, width):
    return (value >> start) & ((1 << width) - 1)


def decode_configuration(data):
    ltv = extract(data, 0, 16)
    threshold = extract(data, 16, 16)
    bonus = extract(data, 32, 16)
    decimals = extract(data, 48, 8)

    return {
        "ltv_bps": ltv,
        "ltv_percent": ltv / 100,
        "liquidation_threshold_bps": threshold,
        "liquidation_threshold_percent": threshold / 100,
        "liquidation_bonus_bps": bonus,
        "liquidation_bonus_percent": bonus / 100,
        "liquidation_bonus_premium_percent": (bonus - BPS) / 100,
        "decimals": decimals,

        "active": bool(extract(data, 56, 1)),
        "frozen": bool(extract(data, 57, 1)),
        "borrowing_enabled": bool(extract(data, 58, 1)),
        "stable_borrowing_enabled": bool(extract(data, 59, 1)),
        "paused": bool(extract(data, 60, 1)),
        "borrowable_in_isolation": bool(extract(data, 61, 1)),
        "siloed_borrowing": bool(extract(data, 62, 1)),
        "flashloan_enabled": bool(extract(data, 63, 1)),

        "reserve_factor_bps": extract(data, 64, 16),
        "reserve_factor_percent": extract(data, 64, 16) / 100,

        "borrow_cap_whole_tokens": extract(data, 80, 36),
        "supply_cap_whole_tokens": extract(data, 116, 36),
        "liquidation_protocol_fee_bps": extract(data, 152, 16),
        "emode_category": extract(data, 168, 8),
        "unbacked_mint_cap_whole_tokens": extract(data, 176, 36),
        "debt_ceiling_raw": extract(data, 212, 40),
        "debt_ceiling_units": extract(data, 212, 40) / 100,

        "virtual_accounting_enabled": bool(extract(data, 252, 1)),
        "unused_high_bits": extract(data, 253, 3),
    }


def read_reserve(session, url, reserve, block_tag):
    address = reserve["address"]

    if not address.startswith("0x") or len(address) != 42:
        raise ValueError(f"Invalid reserve address: {address}")

    call_data = GET_RESERVE_DATA_SELECTOR + address[2:].lower().zfill(64)

    response = eth_call(session, url, POOL, call_data, block_tag)
    words = decode_words(response, 15)

    config = decode_configuration(words[0])

    if config["decimals"] != reserve["decimals"]:
        raise ValueError(
            f"Decimals mismatch for {reserve['symbol']}: "
            f"inventory={reserve['decimals']}, "
            f"configuration={config['decimals']}"
        )

    if config["unused_high_bits"] != 0:
        raise ValueError("Unexpected nonzero unused bits (253-255).")

    return {
        "address": address,
        "symbol": reserve["symbol"],
        "configuration": config,
        "reserve_data": {
            "liquidity_index_ray": str(words[1]),
            "current_liquidity_rate_ray": str(words[2]),
            "current_liquidity_rate_annualized_percent": words[2] / RAY * 100,
            "variable_borrow_index_ray": str(words[3]),
            "current_variable_borrow_rate_ray": str(words[4]),
            "current_variable_borrow_rate_annualized_percent": words[4] / RAY * 100,
            "current_stable_borrow_rate_ray": str(words[5]),
            "current_stable_borrow_rate_annualized_percent": words[5] / RAY * 100,
            "last_update_timestamp": words[6],
            "reserve_id": words[7],
            "a_token_address": decode_address(words[8]),
            "stable_debt_token_address": decode_address(words[9]),
            "variable_debt_token_address": decode_address(words[10]),
            "interest_rate_strategy_address": decode_address(words[11]),
            "accrued_to_treasury_scaled": str(words[12]),
            "unbacked_scaled": str(words[13]),
            "isolation_mode_total_debt": str(words[14]),
        },
    }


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

        for reserve in reserves:
            result = read_reserve(session, url, reserve, block_tag)
            results.append(result)

            cfg = result["configuration"]

            print(
                f"{reserve['symbol']:<10} "
                f"active={cfg['active']} "
                f"borrow={cfg['borrowing_enabled']} "
                f"frozen={cfg['frozen']} "
                f"LTV={cfg['ltv_percent']}% "
                f"threshold={cfg['liquidation_threshold_percent']}% "
                f"bonus={cfg['liquidation_bonus_percent']}%"
            )

    snapshot = {
        "project": "Unified Crypto Intelligence Platform",
        "dataset": "Polygon Aave V3 reserve configuration",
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
        "reserves": results,
    }

    timestamp = datetime.now(timezone.utc).strftime(
        "%Y%m%dT%H%M%S%fZ"
    )

    output_file = DATA_DIR / (
        f"polygon_aave_configuration_{timestamp}_block_{block_number}.json"
    )

    with output_file.open("x") as file:
        json.dump(snapshot, file, indent=2)
        file.write("\n")

    print("\nConfiguration snapshot successfully saved.")
    print(f"Block: {block_number}")
    print(f"Reserves: {len(results)}")
    print(f"Output: {output_file.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
