"""Protocol adapter interface.

The scoring module used to assume Aave V3: 50% close factor normally, 100%
below HF 0.95, a fixed liquidation bonus. That is correct for Aave and wrong
for everything else. Morpho has no close factor. HyperLend's isolated pools
carry their own parameters. Compound's liquidation incentive is per-asset.

So the parameters move behind this interface. `scoring.py` then takes
`LiquidationParams` and stops caring which protocol produced them.
"""

from __future__ import annotations

from abc import ABC, abstractmethod
from dataclasses import dataclass
from decimal import Decimal


@dataclass(frozen=True)
class LiquidationParams:
    """Everything a scorer needs to know about one market's liquidation rules."""

    protocol: str
    market: str
    liquidation_bonus: Decimal      # e.g. 0.05 = 5%
    close_factor: Decimal           # fraction of debt repayable per call
    deep_close_factor: Decimal | None = None   # Aave-style escalation
    deep_hf_threshold: Decimal | None = None   # HF below which it escalates
    liquidation_threshold: Decimal = Decimal("0.8")
    flash_loan_fee_bps: int = 5

    def effective_close_factor(self, health_factor: Decimal) -> Decimal:
        """Aave escalates the close factor when the position is deep underwater.

        Protocols without that rule simply return the flat value.
        """
        if (
            self.deep_close_factor is not None
            and self.deep_hf_threshold is not None
            and health_factor < self.deep_hf_threshold
        ):
            return self.deep_close_factor
        return self.close_factor


@dataclass(frozen=True)
class AccountState:
    """A borrower's position at one block, normalised across protocols."""

    wallet: str
    health_factor: Decimal
    debt_usd: Decimal
    collateral_usd: Decimal
    block_number: int | None = None
    protocol: str = ""
    market: str = ""

    @property
    def liquidatable(self) -> bool:
        return self.debt_usd > 0 and self.health_factor < Decimal("1")


class ProtocolAdapter(ABC):
    """Read-only description of a lending protocol on one chain.

    Implementations must not sign, send, or hold keys. Building calldata is
    allowed; broadcasting it is the executor's job.
    """

    name: str

    @abstractmethod
    def liquidation_params(self, market: str) -> LiquidationParams:
        """Return the liquidation rules for a market."""

    @abstractmethod
    def decode_account_data(self, raw_hex: str, wallet: str) -> AccountState:
        """Turn a raw `getUserAccountData`-style response into AccountState."""

    def is_liquidatable(self, state: AccountState) -> bool:
        return state.liquidatable

    def supports_flash_loans(self) -> bool:
        return True
