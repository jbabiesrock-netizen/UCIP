"""Aave V3 adapter.

Aave's `getUserAccountData` returns six uint256 values in a fixed order:
collateral, debt, available borrows, liquidation threshold (bps), LTV (bps),
health factor (1e18). The health factor is `uint256.max` when there is no
debt, which must be handled explicitly rather than treated as a huge number.
"""

from __future__ import annotations

from decimal import Decimal

from protocols.base import AccountState, LiquidationParams, ProtocolAdapter

UINT256_MAX = (1 << 256) - 1
USD_SCALE = Decimal(10) ** 8
HEALTH_FACTOR_SCALE = Decimal(10) ** 18
BPS = Decimal(10_000)


class AaveV3Adapter(ProtocolAdapter):
    name = "aave_v3"

    def __init__(self, pool_address: str, *, chain_id: int):
        self.pool_address = pool_address
        self.chain_id = chain_id

    def liquidation_params(self, market: str) -> LiquidationParams:
        return LiquidationParams(
            protocol=self.name,
            market=market,
            liquidation_bonus=Decimal("0.05"),
            close_factor=Decimal("0.5"),
            deep_close_factor=Decimal("1.0"),
            deep_hf_threshold=Decimal("0.95"),
            liquidation_threshold=Decimal("0.825"),
            flash_loan_fee_bps=5,
        )

    def decode_account_data(self, raw_hex: str, wallet: str) -> AccountState:
        payload = raw_hex[2:] if raw_hex.startswith("0x") else raw_hex
        if len(payload) != 6 * 64:
            raise ValueError(
                f"expected 6 words (384 hex chars), got {len(payload)}"
            )
        values = [int(payload[i * 64:(i + 1) * 64], 16) for i in range(6)]
        collateral, debt, _available, _threshold, _ltv, hf = values

        # Aave returns uint256.max for "no debt". That is not a health factor.
        health_factor = (
            Decimal("1e30") if hf == UINT256_MAX
            else Decimal(hf) / HEALTH_FACTOR_SCALE
        )

        return AccountState(
            wallet=wallet,
            health_factor=health_factor,
            debt_usd=Decimal(debt) / USD_SCALE,
            collateral_usd=Decimal(collateral) / USD_SCALE,
            protocol=self.name,
        )
