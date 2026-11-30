"""
UCIP Borrower Discovery Engine

Discovers debt-bearing Aave V3 borrower positions
through The Graph.

Research only:
- No wallet connections
- No private keys
- No transactions
- No liquidation execution
"""

import json
import os
import sys
import requests

from pathlib import Path
from datetime import datetime, timezone
from decimal import Decimal

from dotenv import load_dotenv


# --------------------------------------------------
# PROJECT PATHS
# --------------------------------------------------

PROJECT_ROOT = Path(__file__).resolve().parents[2]

DATA_DIRECTORY = (
    PROJECT_ROOT
    / "data"
    / "onchain"
    / "borrower_discovery"
)


# --------------------------------------------------
# ENVIRONMENT
# --------------------------------------------------

load_dotenv(PROJECT_ROOT / ".env")

GRAPH_API_KEY = os.getenv("SUBGRAPH_API")
POLYGON_RPC_URL = os.getenv("POLYGON_RPC_URL")


# --------------------------------------------------
# NETWORK CONFIGURATION
# --------------------------------------------------

CHAIN_ID = 137

EXPECTED_DEPLOYMENT = (
    "QmceoHP3ekxJ6JYqAXhqrVgv8rb9WXumrGe1ZhVZah8Ar5"
)

AAVE_POLYGON_SUBGRAPH_ID = os.getenv("AAVE_POLYGON_SUBGRAPH_ID")

GRAPH_GATEWAY_BASE_URL = "https:" + "/" + "/" + "gateway.thegraph.com/api/subgraphs/id/"


def build_graph_url(subgraph_id):
    """Build the Graph gateway endpoint from a subgraph deployment ID.

    Returns None when no ID is configured, so callers can fail closed
    before any network request is attempted.
    """
    if not subgraph_id:
        return None
    return f"{GRAPH_GATEWAY_BASE_URL}{subgraph_id}"


GRAPH_URL = build_graph_url(AAVE_POLYGON_SUBGRAPH_ID)

PAGE_SIZE = 100
MAX_INDEXING_LAG = 1000

REQUEST_TIMEOUT = 30

# --------------------------------------------------
# GRAPH CONNECTION
# --------------------------------------------------

def validate_environment():
    """Ensure required environment variables exist."""

    missing = []

    if not GRAPH_API_KEY:
        missing.append("SUBGRAPH_API")

    if not POLYGON_RPC_URL:
        missing.append("POLYGON_RPC_URL")

    if not AAVE_POLYGON_SUBGRAPH_ID:
        missing.append("AAVE_POLYGON_SUBGRAPH_ID")

    if missing:
        raise EnvironmentError(
            f"Missing required environment variables: {', '.join(missing)}"
        )

def graph_query(query, variables=None):
    """Submit a read-only GraphQL query with response validation."""
    validate_environment()

    headers = {
        "Authorization": f"Bearer {GRAPH_API_KEY}"
    }

    payload = {
        "query": query,
        "variables": variables or {}
    }

    try:
        response = requests.post(
            GRAPH_URL,
            json=payload,
            headers=headers,
            timeout=REQUEST_TIMEOUT
        )
        response.raise_for_status()
        result = response.json()

    except requests.RequestException:
        raise RuntimeError("The Graph request failed.") from None
    except ValueError:
        raise RuntimeError("The Graph returned invalid JSON.") from None

    if not isinstance(result, dict):
        raise RuntimeError("Invalid Graph response structure.")

    if result.get("errors"):
        raise RuntimeError("The Graph reported a GraphQL error.")

    data = result.get("data")

    if not isinstance(data, dict):
        raise RuntimeError("Graph response did not contain valid data.")

    return data

# --------------------------------------------------
# GRAPH INDEXING HEALTH
# --------------------------------------------------

def get_polygon_block():
    """Verify Polygon network identity and retrieve its latest block."""
    validate_environment()

    def rpc_request(method):
        payload = {
            "jsonrpc": "2.0",
            "method": method,
            "params": [],
            "id": 1
        }

        try:
            response = requests.post(
                POLYGON_RPC_URL,
                json=payload,
                timeout=REQUEST_TIMEOUT
            )
            response.raise_for_status()
            result = response.json()

        except requests.RequestException:
            raise RuntimeError("Polygon RPC request failed.") from None
        except ValueError:
            raise RuntimeError("Polygon RPC returned invalid JSON.") from None

        if not isinstance(result, dict):
            raise RuntimeError("Invalid Polygon RPC response.")

        if result.get("error"):
            raise RuntimeError("Polygon RPC reported an error.")

        value = result.get("result")

        if not isinstance(value, str):
            raise RuntimeError("Invalid Polygon RPC result.")

        return value


    chain_id_result = rpc_request("eth_chainId")

    if (
        not chain_id_result.startswith("0x")
        or len(chain_id_result) < 3
        or any(c not in "0123456789abcdefABCDEF"
               for c in chain_id_result[2:])
    ):
        raise RuntimeError("Invalid Polygon RPC chain ID.")

    actual_chain_id = int(chain_id_result, 16)

    if actual_chain_id != CHAIN_ID:
        raise RuntimeError(
            f"Wrong network: expected chain ID {CHAIN_ID}, "
            f"received {actual_chain_id}."
        )

    block_result = rpc_request("eth_blockNumber")


    if (
        not block_result.startswith("0x")
        or len(block_result) < 3
        or any(c not in "0123456789abcdefABCDEF"
               for c in block_result[2:])
    ):
        raise RuntimeError("Invalid Polygon block response.")

    return int(block_result, 16)


def get_graph_health():
    """Check Graph deployment identity and indexing freshness."""
    query = """
    {
        _meta {
            deployment
            hasIndexingErrors
            block {
                number
            }
        }
    }
    """

    data = graph_query(query)
    meta = data.get("_meta")

    if not isinstance(meta, dict):
        raise RuntimeError("Missing Graph indexing metadata.")

    deployment = meta.get("deployment")
    block_data = meta.get("block")
    indexing_errors = meta.get("hasIndexingErrors")

    if deployment != EXPECTED_DEPLOYMENT:
        raise RuntimeError("Unexpected Graph deployment.")

    if not isinstance(block_data, dict):
        raise RuntimeError("Invalid Graph block metadata.")

    graph_block = block_data.get("number")

    if (
        not isinstance(graph_block, int)
        or isinstance(graph_block, bool)
        or graph_block < 0
    ):
        raise RuntimeError("Invalid Graph indexed block.")

    if not isinstance(indexing_errors, bool):
        raise RuntimeError("Invalid Graph indexing error status.")

    polygon_block = get_polygon_block()
    indexing_lag = polygon_block - graph_block

    if indexing_lag < 0:
        raise RuntimeError(
            "Graph block is ahead of the Polygon RPC block."
        )

    return {
        "deployment": deployment,
        "graph_indexed_block": graph_block,
        "polygon_rpc_block": polygon_block,
        "indexing_lag_blocks": indexing_lag,
        "has_indexing_errors": indexing_errors,
        "within_configured_lag_threshold": (
            indexing_lag <= MAX_INDEXING_LAG
        ),
    }


# --------------------------------------------------
# BORROWER POSITION DISCOVERY
# --------------------------------------------------

def get_debt_positions_page(cursor=None):
    """Fetch one page of debt-bearing positions using safe cursor
pagination."""

    if cursor is None:
        where_filter = '{ currentTotalDebt_gt: "0" }'
        variables = {}
    else:
        where_filter = '{ currentTotalDebt_gt: "0", id_gt: $cursor }'
        variables = {"cursor": cursor}

    query = f"""
    query DebtPositions($cursor: ID) {{
        userReserves(
            first: {PAGE_SIZE}
            orderBy: id
            orderDirection: asc
            where: {where_filter}
        ) {{
            id
            user {{
                id
            }}
            reserve {{
                symbol
                underlyingAsset
                decimals
            }}
            currentTotalDebt
        }}
    }}
    """

    data = graph_query(query, variables)
    positions = data.get("userReserves")

    if not isinstance(positions, list):
        raise RuntimeError("Invalid borrower position response.")

    return positions

# --------------------------------------------------
# PAGINATION AND BORROWER AGGREGATION
# --------------------------------------------------


def discover_borrowers(max_pages=100):
    """Discover debt-bearing positions and deduplicate borrowers."""

    if not isinstance(max_pages, int) or isinstance(max_pages, bool):
        raise ValueError("max_pages must be an integer.")

    if max_pages < 1:
        raise ValueError("max_pages must be positive.")

    borrowers = {}
    seen_position_ids = set()
    cursor = None
    pages_scanned = 0
    positions_scanned = 0
    pagination_complete = False

    for _ in range(max_pages):
        positions = get_debt_positions_page(cursor)
        pages_scanned += 1

        if not positions:
            pagination_complete = True
            break

        last_id = None

        for position in positions:
            if not isinstance(position, dict):
                raise RuntimeError("Invalid position record.")

            position_id = position.get("id")
            user_data = position.get("user")
            reserve_data = position.get("reserve")

            if not isinstance(position_id, str) or not position_id:
                raise RuntimeError("Invalid position ID.")

            if not isinstance(user_data, dict):
                raise RuntimeError("Invalid position identity.")

            if not isinstance(reserve_data, dict):
                raise RuntimeError("Invalid reserve metadata.")

            if cursor is not None and position_id <= cursor:
                raise RuntimeError("Position IDs are not increasing.")

            if last_id is not None and position_id <= last_id:
                raise RuntimeError("Position IDs are not strictly ordered.")

            user_address = user_data.get("id")
            symbol = reserve_data.get("symbol")
            asset_address = reserve_data.get("underlyingAsset")
            decimals = reserve_data.get("decimals")
            raw_debt = position.get("currentTotalDebt")

            for address, label in (
                (user_address, "borrower"),
                (asset_address, "underlying asset"),
            ):
                if (
                    not isinstance(address, str)
                    or len(address) != 42
                    or not address.startswith("0x")
                    or any(c not in "0123456789abcdefABCDEF"
                           for c in address[2:])
                ):
                    raise RuntimeError(f"Invalid {label} address.")

            if not isinstance(symbol, str) or not symbol:
                raise RuntimeError("Invalid reserve symbol.")

            if (
                not isinstance(decimals, int)
                or isinstance(decimals, bool)
                or not 0 <= decimals <= 255
            ):
                raise RuntimeError("Invalid reserve decimals.")

            if not isinstance(raw_debt, str) or not raw_debt.isdigit():
                raise RuntimeError("Invalid raw debt amount.")

            if int(raw_debt) <= 0:
                raise RuntimeError("Unexpected non-positive debt position.")

            if position_id in seen_position_ids:
                raise RuntimeError("Duplicate position ID encountered.")

            seen_position_ids.add(position_id)
            positions_scanned += 1
            last_id = position_id

            borrower_key = user_address.lower()

            if borrower_key not in borrowers:
                borrowers[borrower_key] = {
                    "address": borrower_key,
                    "positions": [],
                }

            debt_amount = Decimal(raw_debt).scaleb(-decimals)

            borrowers[borrower_key]["positions"].append({
                "position_id": position_id,
                "reserve_symbol": symbol,
                "underlying_asset": asset_address.lower(),
                "decimals": decimals,
                "raw_debt": raw_debt,
                "indexed_debt_amount": str(debt_amount),
            })

        if last_id is None or last_id == cursor:
            raise RuntimeError("Pagination cursor did not advance.")

        cursor = last_id

        if len(positions) < PAGE_SIZE:
            pagination_complete = True
            break

    return {
        "borrowers": list(borrowers.values()),
        "unique_borrowers": len(borrowers),
        "positions_scanned": positions_scanned,
        "pages_scanned": pages_scanned,
        "pagination_complete": pagination_complete,
        "last_cursor": cursor,
    }

# --------------------------------------------------
# DISCOVERY SNAPSHOT
# --------------------------------------------------

def save_discovery_snapshot(graph_health, discovery):
    """Save an auditable borrower discovery snapshot."""

    timestamp = datetime.now(timezone.utc)

    snapshot = {
        "project": "Unified Crypto Intelligence Platform",
        "engine": "borrower_discovery",
        "timestamp_utc": timestamp.isoformat(),
        "scan_status": (
            "complete" if discovery["pagination_complete"] else "incomplete"
        ),
        "complete_inventory": discovery["pagination_complete"],
        "network": "Polygon",
        "chain_id": CHAIN_ID,

        "source": {
            "provider": "The Graph",
            "deployment": graph_health["deployment"],
            "graph_indexed_block": graph_health["graph_indexed_block"],
            "polygon_rpc_block": graph_health["polygon_rpc_block"],
            "indexing_lag_blocks": graph_health["indexing_lag_blocks"],
            "has_indexing_errors": graph_health["has_indexing_errors"],
            "within_configured_lag_threshold": (
                graph_health["within_configured_lag_threshold"]
            )
        },

        "discovery": {
            "pages_scanned": discovery["pages_scanned"],
            "positions_scanned": discovery["positions_scanned"],
            "unique_borrowers": discovery["unique_borrowers"],
            "pagination_complete": discovery["pagination_complete"],
            "last_cursor": discovery["last_cursor"],
            "borrowers": discovery["borrowers"]
        },

        "safety": {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "transaction_sent": False,
            "liquidation_execution_enabled": False
        },

        "limitations": [
            "Graph debt values are indexed values, not live balances.",
            "Borrower candidates require direct Pool verification.",
            "Health factor alone does not prove liquidation profitability or executability.",
            "An incomplete pagination scan is not a complete borrower inventory.",
            "Graph indexing lag must be considered when interpreting discovery results."
        ]
    }

    filename = (
        "borrower_discovery_"
        + timestamp.strftime("%Y%m%dT%H%M%S%fZ")
        + ".json"
    )

    DATA_DIRECTORY.mkdir(parents=True, exist_ok=True)
    output_path = DATA_DIRECTORY / filename

    with output_path.open("x", encoding="utf-8") as file:
        json.dump(snapshot, file, indent=2)

    return output_path

# --------------------------------------------------
# MAIN ENGINE
# --------------------------------------------------

def run_discovery(max_pages=100):
    """Run the complete read-only borrower discovery process."""

    print("\nUCIP BORROWER DISCOVERY")
    print("=" * 60)

    validate_environment()

    print("Checking Graph indexing health...")

    graph_health = get_graph_health()

    print("Graph block:", graph_health["graph_indexed_block"])
    print("Polygon block:", graph_health["polygon_rpc_block"])
    print("Indexing lag:", graph_health["indexing_lag_blocks"])

    if graph_health["has_indexing_errors"]:
        raise RuntimeError("Graph reports indexing errors.")

    if not graph_health["within_configured_lag_threshold"]:
        raise RuntimeError(
            "Graph indexing lag exceeds configured threshold."
        )

    print("\nDiscovering debt-bearing positions...")

    discovery = discover_borrowers(max_pages=max_pages)

    print("Pages scanned:", discovery["pages_scanned"])
    print("Positions discovered:", discovery["positions_scanned"])
    print("Unique borrowers:", discovery["unique_borrowers"])
    print("Pagination complete:", discovery["pagination_complete"])

    snapshot_path = save_discovery_snapshot(
        graph_health,
        discovery
    )

    print("\nSnapshot saved:", snapshot_path)
    print("Read-only:", True)
    print("Transactions sent:", False)

    if not discovery["pagination_complete"]:
        print("\nWARNING: Discovery scan is incomplete.")

    print("\nDISCOVERY FINISHED")

    return snapshot_path


if __name__ == "__main__":
    try:
        run_discovery()

    except Exception as error:
        print("\nDISCOVERY FAILED:", error)
        sys.exit(1)
