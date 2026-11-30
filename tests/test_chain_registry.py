"""Tests for the chain registry and protocol adapters.

These exist to prove the two properties the migration depends on:

1. No chain is privileged in code — Polygon, Base, Arbitrum and HyperEVM are
   all just registry entries.
2. Aave's liquidation rules are data (LiquidationParams), not constants baked
   into the scorer, so a second protocol can supply different ones.
"""

from decimal import Decimal

import pytest

from chain.registry import (
    UnknownChainError,
    executable_chains,
    get_chain,
    list_chains,
    resolve_chain,
)
from protocols.aave_v3 import UINT256_MAX, AaveV3Adapter
from protocols.base import LiquidationParams


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------


def test_get_chain_by_id():
    assert get_chain(137).short_name == "polygon"
    assert get_chain(8453).short_name == "base"
    assert get_chain(999).short_name == "hyperevm"


def test_unknown_chain_id_raises_with_helpful_message():
    with pytest.raises(UnknownChainError) as exc:
        get_chain(1)
    assert "Unknown chain id" in str(exc.value)
    assert "8453" in str(exc.value)  # tells the caller what is known


def test_resolve_chain_accepts_name_and_id():
    assert resolve_chain("base").chain_id == 8453
    assert resolve_chain("BASE").chain_id == 8453
    assert resolve_chain("Base Mainnet").chain_id == 8453
    assert resolve_chain("8453").chain_id == 8453
    assert resolve_chain(8453).chain_id == 8453


def test_resolve_unknown_name_raises():
    with pytest.raises(UnknownChainError):
        resolve_chain("solana")


def test_every_mainnet_chain_has_flash_loan_sources():
    for chain in list_chains(mainnet_only=True):
        assert chain.supports_flash_loans(), f"{chain.name} has no flash source"


def test_cheapest_flash_source_prefers_balancer():
    base = get_chain(8453)
    cheapest = base.cheapest_flash_source()
    assert cheapest.name == "BalancerV2"
    assert cheapest.fee_bps == 0


def test_hyperevm_only_has_hyperlend():
    hyper = get_chain(999)
    assert [s.name for s in hyper.flash_loan_sources] == ["HyperLend"]


def test_executable_chains_excludes_testnets():
    ids = {c.chain_id for c in executable_chains()}
    assert 84532 not in ids
    assert 8453 in ids


def test_address_for_missing_protocol_raises():
    with pytest.raises(UnknownChainError) as exc:
        get_chain(8453).address_for("compound")
    assert "compound" in str(exc.value)


def test_mempool_flag_is_recorded():
    assert get_chain(137).has_public_mempool is True
    assert get_chain(8453).has_public_mempool is False
    assert get_chain(42161).has_public_mempool is False


# --------------------------------------------------------------------------
# LiquidationParams
# --------------------------------------------------------------------------


def test_aave_close_factor_escalates_below_095():
    params = AaveV3Adapter("0x0", chain_id=8453).liquidation_params("core")
    assert params.effective_close_factor(Decimal("0.99")) == Decimal("0.5")
    assert params.effective_close_factor(Decimal("0.94")) == Decimal("1.0")
    assert params.effective_close_factor(Decimal("0.95")) == Decimal("0.5")


def test_protocol_without_escalation_returns_flat_factor():
    flat = LiquidationParams(
        protocol="morpho",
        market="wstETH/USDC",
        liquidation_bonus=Decimal("0.04"),
        close_factor=Decimal("1.0"),
        deep_close_factor=None,
        deep_hf_threshold=None,
    )
    assert flat.effective_close_factor(Decimal("0.5")) == Decimal("1.0")
    assert flat.effective_close_factor(Decimal("1.5")) == Decimal("1.0")


# --------------------------------------------------------------------------
# Aave adapter decoding
# --------------------------------------------------------------------------


def _word(value: int) -> str:
    return f"{value:064x}"


def test_decode_account_data_reads_six_words():
    adapter = AaveV3Adapter("0x0", chain_id=8453)
    # collateral 1000 USD, debt 900 USD, hf 0.9
    payload = "0x" + "".join([
        _word(1000 * 10**8),
        _word(900 * 10**8),
        _word(0),
        _word(8250),
        _word(8000),
        _word(int(Decimal("0.9") * 10**18)),
    ])
    state = adapter.decode_account_data(payload, "0xabc")
    assert state.collateral_usd == Decimal("1000")
    assert state.debt_usd == Decimal("900")
    assert state.health_factor == Decimal("0.9")
    assert state.liquidatable is True


def test_decode_account_data_handles_max_health_factor():
    adapter = AaveV3Adapter("0x0", chain_id=8453)
    payload = "0x" + "".join([
        _word(0), _word(0), _word(0), _word(0), _word(0), _word(UINT256_MAX),
    ])
    state = adapter.decode_account_data(payload, "0xabc")
    assert state.debt_usd == 0
    assert state.liquidatable is False


def test_decode_rejects_wrong_length():
    adapter = AaveV3Adapter("0x0", chain_id=8453)
    with pytest.raises(ValueError):
        adapter.decode_account_data("0x" + "00" * 10, "0xabc")


class TestLowCompetitionChains:
    """The less-crowded candidates, pinned so they cannot drift silently."""

    def test_monad_is_a_native_aave_chain(self):
        chain = resolve_chain("monad")
        assert chain.chain_id == 143
        assert chain.address_for("aave_v3") == "0x69a5F9AD4f96ebf0a0C792dD42a01cC5C0102fef"
        assert chain.supports_flash_loans()

    def test_monad_has_no_public_mempool(self):
        # Local-mempool design: no gas auction to lose, so private orderflow
        # buys nothing here. The submission strategy depends on this flag.
        assert resolve_chain(143).has_public_mempool is False

    def test_xlayer_is_a_native_aave_chain(self):
        chain = resolve_chain("xlayer")
        assert chain.chain_id == 196
        assert chain.address_for("aave_v3") == "0xE3F3Caefdd7180F884c01E57f65Df979Af84f116"

    def test_plasma_is_a_native_aave_chain(self):
        chain = resolve_chain("plasma")
        assert chain.chain_id == 9745
        assert chain.address_for("aave_v3") == "0x925a2A7214Ed92428B5b1B090F80b25700095e12"

    def test_ink_is_flagged_as_a_fork_not_aave(self):
        chain = resolve_chain("ink")
        assert "aave_v3" not in chain.protocol_addresses
        assert "tydro" in chain.protocol_addresses

    def test_sonic_is_present_but_not_recommended(self):
        chain = resolve_chain("sonic")
        assert chain.chain_id == 146
        assert "REJECTED" in chain.notes

    def test_all_mainnet_chains_have_unique_ids_and_names(self):
        ids = [c.chain_id for c in list_chains()]
        names = [c.short_name for c in list_chains()]
        assert len(ids) == len(set(ids))
        assert len(names) == len(set(names))

    def test_every_mainnet_chain_resolves_its_rpc_env_var(self):
        for chain in list_chains(mainnet_only=True):
            assert chain.rpc_env_var.endswith("_RPC_URL")
