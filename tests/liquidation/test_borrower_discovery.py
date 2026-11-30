import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from unittest.mock import patch, Mock

from engines.liquidation import borrower_discovery as discovery


def make_position(
    position_id,
    borrower,
    asset,
    symbol="USDC",
    decimals=6,
    raw_debt="1000000",
):
    """Create a simulated Graph borrower position."""

    return {
        "id": position_id,
        "user": {"id": borrower},
        "reserve": {
            "symbol": symbol,
            "underlyingAsset": asset,
            "decimals": decimals,
        },
        "currentTotalDebt": raw_debt,
    }


BORROWER_A = "0x" + "a" * 40
BORROWER_B = "0x" + "b" * 40
ASSET_A = "0x" + "1" * 40
ASSET_B = "0x" + "2" * 40

class TestBorrowerDiscovery(unittest.TestCase):

    @patch.object(discovery, "get_debt_positions_page")
    def test_multiple_positions_for_one_borrower(self, mock_page):

        first_position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
            "USDC",
            6,
            "1500000",
        )

        second_position = make_position(
            "position-002",
            BORROWER_A,
            ASSET_B,
            "DAI",
            18,
            "2000000000000000000",
        )

        mock_page.side_effect = [
            [first_position, second_position],
            [],
        ]

        result = discovery.discover_borrowers()

        self.assertEqual(result["unique_borrowers"], 1)
        self.assertEqual(result["positions_scanned"], 2)

        borrower = result["borrowers"][0]

        self.assertEqual(borrower["address"], BORROWER_A)
        self.assertEqual(len(borrower["positions"]), 2)

        self.assertEqual(
            borrower["positions"][0]["indexed_debt_amount"],
            "1.500000",
        )

        self.assertEqual(
            borrower["positions"][1]["indexed_debt_amount"],
            "2.000000000000000000",
        )

    @patch.object(discovery, "get_debt_positions_page")
    def test_pagination_across_multiple_pages(self, mock_page):

        first_page = [
            make_position("position-001", BORROWER_A, ASSET_A),
            make_position("position-002", BORROWER_B, ASSET_B),
        ]

        second_page = [
            make_position("position-003", BORROWER_A, ASSET_B),
        ]

        mock_page.side_effect = [first_page, second_page]

        with patch.object(discovery, "PAGE_SIZE", 2):
            result = discovery.discover_borrowers(max_pages=2)

        self.assertEqual(result["pages_scanned"], 2)
        self.assertEqual(result["positions_scanned"], 3)
        self.assertEqual(result["unique_borrowers"], 2)
        self.assertTrue(result["pagination_complete"])

        self.assertEqual(
            mock_page.call_args_list[0].args,
            (None,),
        )

        self.assertEqual(
            mock_page.call_args_list[1].args,
            ("position-002",),
        )
    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_invalid_borrower_address(self, mock_page):

        invalid_position = make_position(
            "position-001",
            "not-a-valid-wallet",
            ASSET_A,
        )

        mock_page.return_value = [invalid_position]

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid borrower address",
        ):
            discovery.discover_borrowers()

    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_invalid_raw_debt(self, mock_page):

        invalid_position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
            raw_debt="not-a-number",
        )

        mock_page.return_value = [invalid_position]

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid raw debt amount",
        ):
            discovery.discover_borrowers()

    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_invalid_reserve_decimals(self, mock_page):

        invalid_position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
            decimals=True,
        )

        mock_page.return_value = [invalid_position]

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid reserve decimals",
        ):
            discovery.discover_borrowers()
    @patch.object(discovery, "get_debt_positions_page")
    def test_empty_page_returns_complete_result(self, mock_page):

        mock_page.return_value = []

        result = discovery.discover_borrowers()

        self.assertEqual(result["borrowers"], [])
        self.assertEqual(result["unique_borrowers"], 0)
        self.assertEqual(result["positions_scanned"], 0)
        self.assertEqual(result["pages_scanned"], 1)
        self.assertTrue(result["pagination_complete"])


    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_zero_debt(self, mock_page):

        invalid_position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
            raw_debt="0",
        )

        mock_page.return_value = [invalid_position]

        with self.assertRaisesRegex(
            RuntimeError,
            "Unexpected non-positive debt position",
        ):
            discovery.discover_borrowers()

    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_decimals_above_255(self, mock_page):

        invalid_position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
            decimals=256,
        )

        mock_page.return_value = [invalid_position]

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid reserve decimals",
        ):
            discovery.discover_borrowers()

    @patch.object(discovery, "get_debt_positions_page")
    def test_incomplete_scan_when_page_limit_reached(self, mock_page):

        position = make_position(
            "position-001",
            BORROWER_A,
            ASSET_A,
        )

        mock_page.return_value = [position]

        with patch.object(discovery, "PAGE_SIZE", 1):
            result = discovery.discover_borrowers(max_pages=1)

        self.assertEqual(result["positions_scanned"], 1)
        self.assertEqual(result["pages_scanned"], 1)
        self.assertFalse(result["pagination_complete"])
        self.assertEqual(result["last_cursor"], "position-001")


    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_non_increasing_position_ids(self, mock_page):

        positions = [
            make_position("position-002", BORROWER_A, ASSET_A),
            make_position("position-001", BORROWER_B, ASSET_B),
        ]

        mock_page.return_value = positions

        with self.assertRaisesRegex(
            RuntimeError,
            "Position IDs are not strictly ordered",
        ):
            discovery.discover_borrowers()

    @patch.object(discovery, "get_debt_positions_page")
    def test_rejects_position_id_not_advancing_between_pages(self, mock_page):

        first_page = [
            make_position("position-001", BORROWER_A, ASSET_A),
        ]

        second_page = [
            make_position("position-001", BORROWER_B, ASSET_B),
        ]

        mock_page.side_effect = [first_page, second_page]

        with patch.object(discovery, "PAGE_SIZE", 1):
            with self.assertRaisesRegex(
                RuntimeError,
                "Position IDs are not increasing",
            ):
                discovery.discover_borrowers(max_pages=2)

    def test_rejects_invalid_max_pages(self):

        for invalid_value in (0, -1):
            with self.subTest(value=invalid_value):
                with self.assertRaisesRegex(
                    ValueError,
                    "max_pages must be positive",
                ):
                    discovery.discover_borrowers(invalid_value)

        for invalid_value in (True, 1.5):
            with self.subTest(value=invalid_value):
                with self.assertRaisesRegex(
                    ValueError,
                    "max_pages must be an integer",
                ):
                    discovery.discover_borrowers(invalid_value)

class TestNetworkSafeguards(unittest.TestCase):

    def make_response(self, data):
        response = Mock()
        response.raise_for_status.return_value = None
        response.json.return_value = data
        return response

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_accepts_polygon_chain_id(self, mock_post, mock_env):
        mock_post.side_effect = [
            self.make_response({"result": "0x89"}),
            self.make_response({"result": "0x123456"}),
        ]

        block = discovery.get_polygon_block()

        self.assertEqual(block, 0x123456)
        self.assertEqual(mock_post.call_count, 2)

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_wrong_chain_id(self, mock_post, mock_env):
        mock_post.return_value = self.make_response(
            {"result": "0x1"}
        )

        with self.assertRaisesRegex(RuntimeError, "Wrong network"):
            discovery.get_polygon_block()

        self.assertEqual(mock_post.call_count, 1)

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_rpc_error(self, mock_post, mock_env):
        mock_post.return_value = self.make_response(
            {"error": {"code": -32603, "message": "Internal error"}}
        )

        with self.assertRaisesRegex(RuntimeError, "RPC reported an error"):
            discovery.get_polygon_block()

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_malformed_rpc_response(self, mock_post, mock_env):
        mock_post.return_value = self.make_response(["unexpected"])

        with self.assertRaisesRegex(RuntimeError, "Invalid Polygon RPC"):
            discovery.get_polygon_block()

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_malformed_graph_response(self, mock_post, mock_env):
        mock_post.return_value = self.make_response(
            {"data": ["unexpected"]}
        )

        with self.assertRaisesRegex(RuntimeError, "Graph response did not contain valid data"):
            discovery.graph_query("{ test }")

    @patch.object(discovery, "get_polygon_block")
    @patch.object(discovery, "graph_query")
    def test_rejects_boolean_graph_block(self, mock_graph, mock_rpc):
        mock_graph.return_value = {
            "_meta": {
                "deployment": discovery.EXPECTED_DEPLOYMENT,
                "block": {"number": True},
                "hasIndexingErrors": False,
            }
        }

        with self.assertRaisesRegex(RuntimeError, "Invalid Graph indexed block"):
            discovery.get_graph_health()

        mock_rpc.assert_not_called()

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_malformed_chain_id(self, mock_post, mock_env):
        mock_post.return_value = self.make_response(
            {"result": "89"}
        )

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid Polygon RPC chain ID",
        ):
            discovery.get_polygon_block()

        self.assertEqual(mock_post.call_count, 1)

    @patch.object(discovery, "validate_environment")
    @patch.object(discovery.requests, "post")
    def test_rejects_malformed_block_number(self, mock_post, mock_env):
        mock_post.side_effect = [
            self.make_response({"result": "0x89"}),
            self.make_response({"result": "0xZZ"}),
        ]

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid Polygon block response",
        ):
            discovery.get_polygon_block()

        self.assertEqual(mock_post.call_count, 2)

    @patch.object(discovery, "get_polygon_block")
    @patch.object(discovery, "graph_query")
    def test_rejects_malformed_graph_block_metadata(
        self, mock_graph, mock_rpc
    ):
        mock_graph.return_value = {
            "_meta": {
                "deployment": discovery.EXPECTED_DEPLOYMENT,
                "block": ["unexpected"],
                "hasIndexingErrors": False,
            }
        }

        with self.assertRaisesRegex(
            RuntimeError,
            "Invalid Graph block metadata",
        ):
            discovery.get_graph_health()

        mock_rpc.assert_not_called()

    def test_snapshot_marks_complete_and_incomplete_inventory(self):
        graph_health = {
            "deployment": discovery.EXPECTED_DEPLOYMENT,
            "graph_indexed_block": 1000,
            "polygon_rpc_block": 1100,
            "indexing_lag_blocks": 100,
            "has_indexing_errors": False,
            "within_configured_lag_threshold": True,
        }

        for complete, expected_status in (
            (True, "complete"),
            (False, "incomplete"),
        ):
            with self.subTest(complete=complete):
                with TemporaryDirectory() as directory:
                    discovery_data = {
                        "pages_scanned": 1,
                        "positions_scanned": 2,
                        "unique_borrowers": 1,
                        "pagination_complete": complete,
                        "last_cursor": "position-002",
                        "borrowers": [],
                    }

                    with patch.object(
                        discovery, "DATA_DIRECTORY", Path(directory)
                    ):
                        snapshot_path = discovery.save_discovery_snapshot(
                            graph_health, discovery_data
                        )

                    snapshot = json.loads(
                        snapshot_path.read_text(encoding="utf-8")
                    )

                    self.assertEqual(
                        snapshot["scan_status"], expected_status
                    )
                    self.assertIs(
                        snapshot["complete_inventory"], complete
                    )
                    self.assertEqual(
                        snapshot["discovery"]["pagination_complete"],
                        complete,
                    )
                    self.assertTrue(snapshot["safety"]["read_only"])
                    self.assertFalse(snapshot["safety"]["wallet_used"])
                    self.assertFalse(
                        snapshot["safety"]["transaction_sent"]
                    )

class TestGraphConfiguration(unittest.TestCase):

    def test_graph_url_uses_configured_subgraph_id(self):
        # Hermetic: does not depend on a developer's local .env.
        url = discovery.build_graph_url("QmTestDeploymentId")

        self.assertEqual(
            url,
            f"{discovery.GRAPH_GATEWAY_BASE_URL}QmTestDeploymentId",
        )
        self.assertIsNone(discovery.build_graph_url(None))
        self.assertIsNone(discovery.build_graph_url(""))

    def test_validate_environment_requires_subgraph_id(self):
        with patch.object(discovery, "GRAPH_API_KEY", "test-key"):
            with patch.object(discovery, "POLYGON_RPC_URL", "test-rpc"):
                with patch.object(
                    discovery, "AAVE_POLYGON_SUBGRAPH_ID", None
                ):
                    with self.assertRaisesRegex(
                        EnvironmentError,
                        "AAVE_POLYGON_SUBGRAPH_ID",
                    ):
                        discovery.validate_environment()
