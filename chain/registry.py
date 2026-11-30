"""Chain registry.

A single source of truth for every chain UCIP can talk to. The verifier,
scanner and executor all ask this module instead of embedding addresses and
chain ids in their own source.

Design rules:

- Every entry is data, never behaviour. Behaviour lives in protocol adapters.
- `flash_loan_sources` is a list of *named* sources, because "can I borrow
  uncollateralised here" is the question that decides whether a venue is
  viable for the executor at all.
- `has_public_mempool` is recorded because it changes the submission
  strategy: on a sequencer chain there is nothing to hide from, so private
  orderflow buys you nothing.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Iterable


class UnknownChainError(KeyError):
    """Raised when a chain is requested that the registry does not know."""


@dataclass(frozen=True)
class FlashLoanSource:
    """A venue that will lend uncollateralised within one transaction."""

    name: str
    address: str
    fee_bps: int  # 0 for Balancer, 5 for Aave V3 (0.05%)
    note: str = ""


@dataclass(frozen=True)
class ChainConfig:
    """Static description of one EVM chain."""

    chain_id: int
    name: str
    short_name: str
    native_symbol: str
    explorer: str
    rpc_env_var: str
    block_time_seconds: float
    has_public_mempool: bool
    is_testnet: bool = False
    flash_loan_sources: tuple[FlashLoanSource, ...] = field(default_factory=tuple)
    # Protocol name -> primary contract address (pool / market / core)
    protocol_addresses: dict[str, str] = field(default_factory=dict)
    notes: str = ""

    def address_for(self, protocol: str) -> str:
        """Return the primary address for a protocol, or raise a clear error."""
        try:
            return self.protocol_addresses[protocol]
        except KeyError as exc:
            known = ", ".join(sorted(self.protocol_addresses)) or "none"
            raise UnknownChainError(
                f"{self.name} has no address for protocol {protocol!r} "
                f"(known: {known})"
            ) from exc

    def supports_flash_loans(self) -> bool:
        return bool(self.flash_loan_sources)

    def cheapest_flash_source(self) -> FlashLoanSource | None:
        if not self.flash_loan_sources:
            return None
        return min(self.flash_loan_sources, key=lambda s: s.fee_bps)


# --------------------------------------------------------------------------
# Registry
# --------------------------------------------------------------------------

_CHAINS: dict[int, ChainConfig] = {
    137: ChainConfig(
        chain_id=137,
        name="Polygon Mainnet",
        short_name="polygon",
        native_symbol="POL",
        explorer="https://polygonscan.com",
        rpc_env_var="POLYGON_RPC_URL",
        block_time_seconds=2.0,
        has_public_mempool=True,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x794a61358D6845594F94dc1DB02A252b5b4814aD",
                fee_bps=5,
            ),
            FlashLoanSource(
                name="BalancerV2",
                address="0xBA12222222228d8Ba445958a75a0704d566BF2C8",
                fee_bps=0,
                note="zero-fee flash loans",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
        },
        notes="Already wired in UCIP v0.5.0. Lowest-friction first live venue.",
    ),
    8453: ChainConfig(
        chain_id=8453,
        name="Base Mainnet",
        short_name="base",
        native_symbol="ETH",
        explorer="https://basescan.org",
        rpc_env_var="BASE_RPC_URL",
        block_time_seconds=2.0,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0xA238Dd80C259a72e81d7e4664a9801593F98d1c5",
                fee_bps=5,
            ),
            FlashLoanSource(
                name="BalancerV2",
                address="0xBA12222222228d8Ba445958a75a0704d566BF2C8",
                fee_bps=0,
                note="zero-fee flash loans",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0xA238Dd80C259a72e81d7e4664a9801593F98d1c5",
            "morpho": "0xBBBBBbbBBb9cC5e90e3b3Af64bdAF62C37EEFFCb",
        },
        notes="Recommended primary. Deep liquidation flow, sequencer ordering.",
    ),
    42161: ChainConfig(
        chain_id=42161,
        name="Arbitrum One",
        short_name="arbitrum",
        native_symbol="ETH",
        explorer="https://arbiscan.io",
        rpc_env_var="ARBITRUM_RPC_URL",
        block_time_seconds=0.25,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x794a61358D6845594F94dc1DB02A252b5b4814aD",
                fee_bps=5,
            ),
            FlashLoanSource(
                name="BalancerV2",
                address="0xBA12222222228d8Ba445958a75a0704d566BF2C8",
                fee_bps=0,
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x794a61358D6845594F94dc1DB02A252b5b4814aD",
        },
        notes="Fastest blocks of the three; FCFS sequencer.",
    ),
    999: ChainConfig(
        chain_id=999,
        name="HyperEVM",
        short_name="hyperevm",
        native_symbol="HYPE",
        explorer="https://hyperevmscan.io",
        rpc_env_var="HYPEREVM_RPC_URL",
        block_time_seconds=1.0,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="HyperLend",
                address="",  # filled at deploy time from HyperLend docs
                fee_bps=5,
                note="Aave V3 fork; only flash venue on HyperEVM",
            ),
        ),
        protocol_addresses={
            "hyperlend": "",
        },
        notes=(
            "Satellite venue. Thin liquidity, low competition. "
            "HyperCore perp liquidations are NOT permissionless — out of scope."
        ),
    ),
    143: ChainConfig(
        chain_id=143,
        name="Monad",
        short_name="monad",
        native_symbol="MON",
        explorer="https://monadscan.com",
        rpc_env_var="MONAD_RPC_URL",
        block_time_seconds=0.4,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x69a5F9AD4f96ebf0a0C792dD42a01cC5C0102fef",
                fee_bps=5,
                note="Native Aave V3 deployment, not a fork",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x69a5F9AD4f96ebf0a0C792dD42a01cC5C0102fef",
            "aave_v3_provider": "0x34793Fb9935F7bB5E5aE920fb963F39063E7A615",
        },
        notes=(
            "PRIMARY CANDIDATE. Native Aave V3 (~$224M supplied / ~$176M borrowed). "
            "No global mempool: validators keep local mempools and RPC nodes forward "
            "txs to the next 3 leaders, so there is no public gas auction to lose. "
            "Also hosts Curvance, Morpho Blue, Euler V2."
        ),
    ),
    196: ChainConfig(
        chain_id=196,
        name="X Layer",
        short_name="xlayer",
        native_symbol="OKB",
        explorer="https://www.oklink.com/xlayer",
        rpc_env_var="XLAYER_RPC_URL",
        block_time_seconds=1.0,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0xE3F3Caefdd7180F884c01E57f65Df979Af84f116",
                fee_bps=5,
                note="Native Aave V3 deployment",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0xE3F3Caefdd7180F884c01E57f65Df979Af84f116",
            "aave_v3_provider": "0xdFf435BCcf782f11187D3a4454d96702eD78e092",
        },
        notes=(
            "SECONDARY. Native Aave V3 (~$146M supplied / ~$80M borrowed). "
            "OKX-aligned OP Stack chain, low searcher density."
        ),
    ),
    9745: ChainConfig(
        chain_id=9745,
        name="Plasma",
        short_name="plasma",
        native_symbol="XPL",
        explorer="https://plasmascan.to",
        rpc_env_var="PLASMA_RPC_URL",
        block_time_seconds=1.0,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x925a2A7214Ed92428B5b1B090F80b25700095e12",
                fee_bps=5,
                note="Native Aave V3 deployment",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x925a2A7214Ed92428B5b1B090F80b25700095e12",
            "aave_v3_provider": "0x061D8e131F26512348ee5FA42e2DF1bA9d6505E9",
        },
        notes=(
            "WATCHLIST. Native Aave V3, high utilisation (borrowed reported above "
            "supplied, which is either genuine leverage or a DefiLlama artefact \u2014 "
            "verify on-chain before trusting). Stablecoin-first chain, so collateral "
            "is mostly correlated and liquidation bonuses are thin."
        ),
    ),
    57073: ChainConfig(
        chain_id=57073,
        name="Ink",
        short_name="ink",
        native_symbol="ETH",
        explorer="https://explorer.inkonchain.com",
        rpc_env_var="INK_RPC_URL",
        block_time_seconds=1.0,
        has_public_mempool=False,
        flash_loan_sources=(
            FlashLoanSource(
                name="Tydro",
                address="",  # fill from Tydro docs before use
                fee_bps=5,
                note="Aave V3 fork; Ink has no native Aave deployment",
            ),
        ),
        protocol_addresses={
            "tydro": "",
        },
        notes=(
            "WATCHLIST. ~$456M in Tydro, almost no competing searchers. Costs an "
            "adapter because it is an Aave fork rather than Aave itself."
        ),
    ),
    146: ChainConfig(
        chain_id=146,
        name="Sonic",
        short_name="sonic",
        native_symbol="S",
        explorer="https://sonicscan.org",
        rpc_env_var="SONIC_RPC_URL",
        block_time_seconds=1.0,
        has_public_mempool=True,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x5362dBb1e601abF3a4c14c22ffEdA64042E5eAA3",
                fee_bps=5,
                note="Native Aave V3, but only ~$2.6M supplied",
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x5362dBb1e601abF3a4c14c22ffEdA64042E5eAA3",
        },
        notes=(
            "REJECTED for now. Aave V3 is live but holds only ~$2.6M supplied; "
            "there is not enough borrow to generate liquidation flow."
        ),
    ),
    84532: ChainConfig(
        chain_id=84532,
        name="Base Sepolia",
        short_name="base-sepolia",
        native_symbol="ETH",
        explorer="https://sepolia.basescan.org",
        rpc_env_var="BASE_SEPOLIA_RPC_URL",
        block_time_seconds=2.0,
        has_public_mempool=False,
        is_testnet=True,
        flash_loan_sources=(
            FlashLoanSource(
                name="AaveV3",
                address="0x07eA79F68B2B3df564D0A34F8e19D9B1e339814b",
                fee_bps=5,
            ),
        ),
        protocol_addresses={
            "aave_v3": "0x07eA79F68B2B3df564D0A34F8e19D9B1e339814b",
        },
        notes="Phase D testnet target.",
    ),
}

_BY_SHORT_NAME = {c.short_name: c for c in _CHAINS.values()}


def get_chain(chain_id: int) -> ChainConfig:
    """Look up a chain by id."""
    try:
        return _CHAINS[int(chain_id)]
    except (KeyError, TypeError, ValueError) as exc:
        known = ", ".join(f"{c.chain_id} ({c.short_name})" for c in _CHAINS.values())
        raise UnknownChainError(
            f"Unknown chain id {chain_id!r}. Known: {known}"
        ) from exc


def resolve_chain(value: str | int) -> ChainConfig:
    """Accept an id, a short name, or a full name."""
    if isinstance(value, int) or (isinstance(value, str) and value.isdigit()):
        return get_chain(int(value))
    key = str(value).strip().lower()
    if key in _BY_SHORT_NAME:
        return _BY_SHORT_NAME[key]
    for chain in _CHAINS.values():
        if chain.name.lower() == key:
            return chain
    known = ", ".join(sorted(_BY_SHORT_NAME))
    raise UnknownChainError(f"Unknown chain {value!r}. Known: {known}")


def list_chains(*, mainnet_only: bool = False, testnet_only: bool = False) -> Iterable[ChainConfig]:
    for chain in sorted(_CHAINS.values(), key=lambda c: c.chain_id):
        if mainnet_only and chain.is_testnet:
            continue
        if testnet_only and not chain.is_testnet:
            continue
        yield chain


def executable_chains() -> Iterable[ChainConfig]:
    """Chains where a flash-funded liquidation is actually possible."""
    return (c for c in list_chains(mainnet_only=True) if c.supports_flash_loans())
