import json
import os
import time
from datetime import datetime, timezone
from pathlib import Path

import requests

ROOT = Path(__file__).resolve().parent.parent
ENV_FILE = ROOT / ".env"
OUTPUT_DIR = ROOT / "data" / "onchain"

POOL = "0x794a61358D6845594F94dc1DB02A252b5b4814aD"

# Aave Pool getReservesList()
GET_RESERVES_SELECTOR = "0xd1946dbc"

# ERC-20 metadata selectors
SYMBOL_SELECTOR = "0x95d89b41"
DECIMALS_SELECTOR = "0x313ce567"


def load_rpc_url():
    url = os.environ.get("POLYGON_RPC_URL")

    if not url and ENV_FILE.exists():
        for line in ENV_FILE.read_text().splitlines():
            line = line.strip()

            if line.startswith("POLYGON_RPC_URL="):
                url = line.split("=", 1)[1].strip()
                url = url.strip("\"'").strip()
                break

    if not url or not url.startswith("https://"):
        raise RuntimeError(
            "POLYGON_RPC_URL is missing or is not an HTTPS endpoint."
        )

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
        raise RuntimeError(
            f"{method} RPC error: {payload['error']}"
        )

    return payload["result"]


def eth_call(session, url, address, data, block_tag):
    return rpc(
        session,
        url,
        "eth_call",
        [
            {"to": address, "data": data},
            block_tag,
        ],
    )


def decode_uint256(data):
    return int(data[-64:], 16)


def decode_address_array(data):
    data = data.removeprefix("0x")

    if len(data) < 128:
        raise ValueError("Reserve-list response is too short.")

    offset = int(data[:64], 16) * 2

    if offset + 64 > len(data):
        raise ValueError("Invalid reserve-list ABI offset.")

    count = int(data[offset:offset + 64], 16)
    start = offset + 64
    required_length = start + count * 64

    if count == 0:
        raise ValueError("Aave returned an empty reserve list.")

    if len(data) < required_length:
        raise ValueError("Reserve-list ABI response is incomplete.")

    addresses = []

    for i in range(count):
        word_start = start + i * 64
        word = data[word_start:word_start + 64]

        if word[:24] != "0" * 24:
            raise ValueError("Invalid address padding in reserve list.")

        addresses.append("0x" + word[24:].lower())

    return addresses


def decode_symbol(data):
    data = data.removeprefix("0x")

    # Standard ABI dynamic string
    if len(data) >= 128:
        try:
            offset = int(data[:64], 16) * 2
            length = int(data[offset:offset + 64], 16)
            start = offset + 64
            end = start + length * 2

            if end > len(data):
                raise ValueError("Incomplete symbol response.")

            raw = bytes.fromhex(data[start:end])
            symbol = raw.decode("utf-8").rstrip("\\x00")

            if symbol.strip():
                return symbol

        except (ValueError, UnicodeDecodeError, IndexError):
            pass

    # Some older tokens return bytes32
    try:
        raw = bytes.fromhex(data[:64])
        symbol = raw.rstrip(b"\\x00").decode("utf-8")

        if symbol.strip():
            return symbol

    except (ValueError, UnicodeDecodeError):
        pass

    return "UNKNOWN"


def main():
    OUTPUT_DIR.mkdir(parents=True, exist_ok=True)

    url = load_rpc_url()

    with requests.Session() as session:
        chain_id = int(
            rpc(session, url, "eth_chainId", []), 16
        )

        if chain_id != 137:
            raise RuntimeError(
                f"Wrong network: expected Polygon chain 137, got {chain_id}"
            )

        # Capture one block and pin every subsequent call to it.
        block = rpc(
            session, url, "eth_getBlockByNumber", ["latest", False]
        )

        block_number = int(block["number"], 16)
        block_tag = hex(block_number)

        reserve_data = eth_call(
            session, url, POOL, GET_RESERVES_SELECTOR, block_tag
        )

        reserve_addresses = decode_address_array(reserve_data)

        if not reserve_addresses:
            raise RuntimeError("Refusing to save an empty reserve inventory.")

        reserves = []

        for address in reserve_addresses:
            symbol_data = eth_call(
                session, url, address, SYMBOL_SELECTOR, block_tag
            )
            decimals_data = eth_call(
                session, url, address, DECIMALS_SELECTOR, block_tag
            )

            reserves.append({
                "address": address,
                "symbol": decode_symbol(symbol_data),
                "decimals": decode_uint256(decimals_data),
            })

            print(
                f"Verified reserve: {reserves[-1]['symbol']} "
                f"({reserves[-1]['decimals']} decimals)"
            )

        block_timestamp = int(block["timestamp"], 16)

        snapshot = {
            "project": "Unified Crypto Intelligence Platform",
            "dataset": "Polygon Aave V3 reserve inventory",
            "network": "Polygon Mainnet",
            "chain_id": chain_id,
            "pool_address": POOL,
            "block_number": block_number,
            "block_hash": block["hash"],
            "block_timestamp_utc": datetime.fromtimestamp(
                block_timestamp, timezone.utc
            ).isoformat(),
            "captured_at_utc": datetime.now(
                timezone.utc
            ).isoformat(),
            "read_only": True,
            "wallet_used": False,
            "reserve_count": len(reserves),
            "reserves": reserves,
        }

        timestamp = datetime.now(timezone.utc).strftime(
            "%Y%m%dT%H%M%SZ"
        )

        output_file = OUTPUT_DIR / (
            f"polygon_aave_reserves_{timestamp}_block_{block_number}.json"
        )

        if len(reserves) != len(reserve_addresses):
            raise RuntimeError("Reserve metadata is incomplete; snapshot not saved.")

        if any(
            not item["symbol"].strip() or item["symbol"] == "UNKNOWN" or not (0 <= item["decimals"] <= 255)
            for item in reserves
        ):
            raise RuntimeError("Invalid token metadata; snapshot not saved.")

        # Exclusive creation prevents accidental overwrites.
        with output_file.open("x") as file:
            json.dump(snapshot, file, indent=2)
            file.write("\n")

        print("\nSnapshot successfully saved.")
        print(f"Block: {block_number}")
        print(f"Reserves: {len(reserves)}")
        print(f"Output: {output_file.relative_to(ROOT)}")


if __name__ == "__main__":
    main()
