"""Tests for Phase A: the verifier and scanner read chain identity from the
registry instead of carrying Polygon literals.

The point of these tests is not that the code runs — it already did. It is that
the chain is now a parameter, so a Monad scan and a Polygon scan go through the
same code path and are labelled correctly.
"""

from __future__ import annotations

import inspect
from decimal import Decimal

import pytest

from chain import resolve_chain
from engines.liquidation import health_factor_verifier as verifier
from engines.liquidation import scanner


# ---------------------------------------------------------------------------
# The literals are actually gone
# ---------------------------------------------------------------------------


class TestNoHardcodedChain:
    def test_verifier_has_no_pool_constant(self):
        assert not hasattr(verifier, "POOL")
        assert not hasattr(verifier, "EXPECTED_CHAIN_ID")

    def test_verifier_source_has_no_polygon_pool_literal(self):
        source = inspect.getsource(verifier)
        assert "0x794a61358D6845594F94dc1DB02A252b5b4814aD" not in source

    def test_scanner_source_has_no_hardcoded_network_label(self):
        source = inspect.getsource(scanner)
        assert '"Polygon Mainnet"' not in source
        assert '"chain_id": 137' not in source

    def test_verifier_accepts_a_chain_argument(self):
        sig = inspect.signature(verifier.verify_borrower)
        assert "chain" in sig.parameters
        assert sig.parameters["chain"].default == "polygon"

    def test_scanner_accepts_a_chain_argument(self):
        for fn in (scanner.build_report, scanner.run_scan):
            assert "chain" in inspect.signature(fn).parameters


# ---------------------------------------------------------------------------
# Reports are labelled from the registry
# ---------------------------------------------------------------------------


class TestReportChainLabelling:
    def test_default_report_is_polygon(self):
        report = scanner.build_report([])
        assert report["network"] == "Polygon Mainnet"
        assert report["chain_id"] == 137
        assert report["chain_short_name"] == "polygon"

    def test_report_can_be_monad(self):
        report = scanner.build_report([], chain="monad")
        assert report["network"] == "Monad"
        assert report["chain_id"] == 143

    def test_report_accepts_a_numeric_chain_id(self):
        report = scanner.build_report([], chain=143)
        assert report["network"] == "Monad"

    def test_unknown_chain_raises_value_error(self):
        with pytest.raises(ValueError, match="Unknown chain"):
            scanner.build_report([], chain="dogecoin")

    def test_report_still_carries_the_safety_flags(self):
        report = scanner.build_report([], chain="monad")
        assert report["safety"] == {
            "read_only": True,
            "wallet_used": False,
            "private_keys_used": False,
            "transaction_sent": False,
            "execution_enabled": False,
        }


class TestSnapshotChainInference:
    def test_snapshot_chain_id_wins_over_the_default(self, tmp_path):
        (tmp_path / "snap.json").write_text(
            """
            {
              "chain_id": 143,
              "network": "Monad",
              "block_number": 42,
              "wallet_address": "0x0000000000000000000000000000000000000001",
              "account_data": {
                "health_factor": "0.9",
                "total_debt_usd_approx": "1000",
                "total_collateral_usd_approx": "1100"
              }
            }
            """,
            encoding="utf-8",
        )
        report, _ = scanner.scan_from_local_snapshots(
            snapshots_dir=tmp_path, persist=False
        )
        # An old Polygon snapshot must not be relabelled as Monad, and a Monad
        # snapshot must not be relabelled as Polygon.
        assert report["chain_id"] == 143
        assert report["network"] == "Monad"

    def test_snapshot_without_chain_id_falls_back_to_default(self, tmp_path):
        (tmp_path / "snap.json").write_text(
            """
            {
              "block_number": 7,
              "wallet_address": "0x0000000000000000000000000000000000000001",
              "account_data": {
                "health_factor": "0.9",
                "total_debt_usd_approx": "1000",
                "total_collateral_usd_approx": "1100"
              }
            }
            """,
            encoding="utf-8",
        )
        report, _ = scanner.scan_from_local_snapshots(
            snapshots_dir=tmp_path, persist=False
        )
        assert report["chain_id"] == 137


# ---------------------------------------------------------------------------
# The verifier resolves pool and RPC from the registry
# ---------------------------------------------------------------------------


def _fake_rpc_factory(chain_id: int, captured: dict):
    """Return a stub rpc_call that records the pool address it was given."""

    def fake_rpc(rpc_url, method, params):
        if method == "eth_chainId":
            return hex(chain_id)
        if method == "eth_blockNumber":
            return hex(1000)
        if method == "web3_sha3":
            return "0x" + "ab" * 32
        if method == "eth_call":
            captured["to"] = params[0]["to"]
            captured["rpc_url"] = rpc_url
            # collateral, debt, available, threshold, ltv, health factor
            words = [
                1100 * 10**8,
                1000 * 10**8,
                0,
                8250,
                8000,
                int(Decimal("0.9") * Decimal(10) ** 18),
            ]
            return "0x" + "".join(f"{w:064x}" for w in words)
        raise AssertionError(f"unexpected method {method}")

    return fake_rpc


class TestVerifierChainResolution:
    def test_monad_uses_the_monad_pool_and_rpc_var(self, monkeypatch, tmp_path):
        monkeypatch.setenv("MONAD_RPC_URL", "https://rpc.monad.example")
        monkeypatch.setattr(verifier, "OUTPUT_DIR", tmp_path)
        captured: dict = {}
        monkeypatch.setattr(
            verifier, "rpc_call", _fake_rpc_factory(143, captured)
        )

        result = verifier.verify_borrower(
            "0x0000000000000000000000000000000000000001", chain="monad"
        )

        assert captured["to"] == resolve_chain("monad").address_for("aave_v3")
        assert captured["rpc_url"] == "https://rpc.monad.example"
        assert result["chain_id"] == 143
        assert result["network"] == "Monad"
        assert result["classification"] == "potentially_liquidatable"

    def test_polygon_still_works_unchanged(self, monkeypatch, tmp_path):
        monkeypatch.setenv("POLYGON_RPC_URL", "https://rpc.polygon.example")
        monkeypatch.setattr(verifier, "OUTPUT_DIR", tmp_path)
        captured: dict = {}
        monkeypatch.setattr(
            verifier, "rpc_call", _fake_rpc_factory(137, captured)
        )

        result = verifier.verify_borrower(
            "0x0000000000000000000000000000000000000001"
        )

        assert captured["to"] == "0x794a61358D6845594F94dc1DB02A252b5b4814aD"
        assert result["network"] == "Polygon Mainnet"

    def test_chain_id_mismatch_is_caught(self, monkeypatch, tmp_path):
        # RPC says Polygon, registry says Monad -> refuse rather than mislabel.
        monkeypatch.setenv("MONAD_RPC_URL", "https://rpc.monad.example")
        monkeypatch.setattr(verifier, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(verifier, "rpc_call", _fake_rpc_factory(137, {}))

        with pytest.raises(RuntimeError, match="Wrong network"):
            verifier.verify_borrower(
                "0x0000000000000000000000000000000000000001", chain="monad"
            )

    def test_missing_rpc_var_names_the_expected_variable(self, monkeypatch):
        monkeypatch.delenv("MONAD_RPC_URL", raising=False)
        with pytest.raises(RuntimeError, match="MONAD_RPC_URL"):
            verifier.verify_borrower(
                "0x0000000000000000000000000000000000000001", chain="monad"
            )

    def test_chain_without_aave_says_so(self):
        # Ink has Tydro, not Aave. The verifier should refuse clearly rather
        # than silently pointing at the wrong contract.
        with pytest.raises(RuntimeError, match="no Aave V3 pool"):
            verifier.verify_borrower(
                "0x0000000000000000000000000000000000000001", chain="ink"
            )

    def test_adapter_crosscheck_agrees(self, monkeypatch, tmp_path):
        monkeypatch.setenv("POLYGON_RPC_URL", "https://rpc.polygon.example")
        monkeypatch.setattr(verifier, "OUTPUT_DIR", tmp_path)
        monkeypatch.setattr(verifier, "rpc_call", _fake_rpc_factory(137, {}))

        result = verifier.verify_borrower(
            "0x0000000000000000000000000000000000000001"
        )
        check = result["adapter_crosscheck"]
        assert check["agrees"] is True
        assert Decimal(check["health_factor"]) == Decimal("0.9")
        assert Decimal(check["debt_usd"]) == Decimal("1000")


class TestWalletValidation:
    @pytest.mark.parametrize(
        "wallet",
        ["", "0x", "nothex", "0x" + "g" * 40, "0x" + "a" * 39],
    )
    def test_bad_wallets_rejected(self, wallet):
        with pytest.raises(ValueError):
            verifier._validate_wallet(wallet)

    def test_good_wallet_accepted(self):
        wallet = "0x" + "a" * 40
        assert verifier._validate_wallet(f"  {wallet}  ") == wallet
