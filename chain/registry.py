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
