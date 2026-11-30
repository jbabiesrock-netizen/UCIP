"""Liquidation opportunity scoring.

Pure arithmetic. No network, no wallet, no keys. Given an Aave account's
position and a market configuration, decide whether a liquidation would be
profitable after gas and slippage, and by how much.

The Aave V3 liquidation mechanics modelled here:

- A position becomes liquidatable when health factor < 1.0.
- The liquidator repays part of the debt (the "close factor").
  Aave uses 50% normally, and 100% when HF < 0.95.
- In exchange the liquidator receives collateral worth
  repay_value * (1 + liquidation_bonus).
- That collateral must then be swapped to the debt asset, which costs
  slippage and gas.

Net profit = bonus_value - slippage_cost - gas_cost.
"""

from __future__ import annotations

from dataclasses import dataclass, asdict
from decimal import Decimal, InvalidOperation

HEALTH_FACTOR_SCALE = Decimal(10) ** 18
DEFAULT_CLOSE_FACTOR = Decimal("0.5")
DEEP_UNDERWATER_CLOSE_FACTOR = Decimal("1.0")
DEEP_UNDERWATER_HF = Decimal("0.95")


def _dec(value, name: str) -> Decimal:
    try:
        result = Decimal(str(value))
    except (InvalidOperation, TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be numeric, got {value!r}") from exc
    if not result.is_finite():
        raise ValueError(f"{name} must be finite, got {value!r}")
    return result


def _decimal_str(value: Decimal) -> str:
    """Render a Decimal as clean fixed-point text for JSON.

    ``Decimal("39.500")`` would otherwise serialise as "39.500", and the
    trailing zeros make saved reports impossible to diff. Quantise to six
    places (sub-cent precision is plenty for USD) then strip the padding.
    """
    text = format(value.quantize(Decimal("0.000001")), "f")
    if "." in text:
        text = text.rstrip("0").rstrip(".")
    return text or "0"


@dataclass(frozen=True)
class LiquidationConfig:
    """Market parameters that shape a liquidation's economics."""

    liquidation_bonus: Decimal = Decimal("0.05")   # 5% typical for volatile assets
    slippage: Decimal = Decimal("0.01")            # 1% assumed DEX slippage
    gas_cost_usd: Decimal = Decimal("0.50")        # Polygon is cheap
    min_net_profit_usd: Decimal = Decimal("5")     # ignore dust
    max_position_usd: Decimal = Decimal("50000")   # risk cap per attempt

    def __post_init__(self) -> None:
        for name in ("liquidation_bonus", "slippage"):
            value = _dec(getattr(self, name), name)
            if not Decimal("0") <= value < Decimal("1"):
                raise ValueError(f"{name} must be in [0, 1), got {value}")
        for name in ("gas_cost_usd", "min_net_profit_usd", "max_position_usd"):
            if _dec(getattr(self, name), name) < 0:
                raise ValueError(f"{name} must be non-negative")


@dataclass
class LiquidationOpportunity:
    wallet: str
    health_factor: Decimal
    debt_usd: Decimal
    collateral_usd: Decimal
    close_factor: Decimal
    repay_usd: Decimal
    bonus_usd: Decimal
    slippage_usd: Decimal
    gas_usd: Decimal
    net_profit_usd: Decimal
    liquidatable: bool
    profitable: bool
    reason: str = ""

    def to_dict(self) -> dict:
        data = asdict(self)
        for key, value in data.items():
            if isinstance(value, Decimal):
                data[key] = _decimal_str(value)
        # `score` is a property, so asdict() cannot see it. Reports and the CLI
        # both display it, and omitting it used to crash the moment a scan
        # actually found something profitable.
        data["score"] = _decimal_str(self.score)
        return data

    @property
    def score(self) -> Decimal:
        """Ranking score: net profit scaled by urgency.

        A position at HF 0.98 is about to be liquidated by someone else, so it
        is worth more than the same profit at HF 0.999. Urgency multiplier is
        capped so an unprofitable trade never outranks a profitable one.
        """
        if not self.profitable:
            return Decimal("0")
        urgency = min(Decimal("1") - self.health_factor, Decimal("0.5"))
        return self.net_profit_usd * (Decimal("1") + urgency)


def close_factor_for(health_factor: Decimal) -> Decimal:
    """Aave V3: 100% close factor when HF < 0.95, otherwise 50%."""
    return (
        DEEP_UNDERWATER_CLOSE_FACTOR
        if health_factor < DEEP_UNDERWATER_HF
        else DEFAULT_CLOSE_FACTOR
    )


def score_position(
    wallet: str,
    health_factor,
    debt_usd,
    collateral_usd,
    config: LiquidationConfig | None = None,
) -> LiquidationOpportunity:
    """Score one account. Never raises on a non-liquidatable account."""
    config = config or LiquidationConfig()

    hf = _dec(health_factor, "health_factor")
    debt = _dec(debt_usd, "debt_usd")
    collateral = _dec(collateral_usd, "collateral_usd")

    if debt < 0 or collateral < 0:
        raise ValueError("debt_usd and collateral_usd must be non-negative")

    if debt == 0:
        return _empty(wallet, hf, debt, collateral, "no_debt")

    liquidatable = hf < Decimal("1")
    if not liquidatable:
        return _empty(wallet, hf, debt, collateral, "healthy")

    close_factor = close_factor_for(hf)
    repay = debt * close_factor

    # Never repay more than the position is worth.
    repay = min(repay, collateral)
    # Respect the risk cap.
    if repay > config.max_position_usd:
        repay = config.max_position_usd

    bonus = repay * config.liquidation_bonus
    slippage = repay * config.slippage
    net = bonus - slippage - config.gas_cost_usd

    profitable = net >= config.min_net_profit_usd

    if repay <= 0:
        reason = "zero_repay"
    elif not profitable:
        reason = "below_min_net_profit"
    else:
        reason = ""

    return LiquidationOpportunity(
        wallet=wallet,
        health_factor=hf,
        debt_usd=debt,
        collateral_usd=collateral,
        close_factor=close_factor,
        repay_usd=repay,
        bonus_usd=bonus,
        slippage_usd=slippage,
        gas_usd=config.gas_cost_usd,
        net_profit_usd=net,
        liquidatable=True,
        profitable=profitable and repay > 0,
        reason=reason,
    )


def _empty(wallet, hf, debt, collateral, reason) -> LiquidationOpportunity:
    zero = Decimal("0")
    return LiquidationOpportunity(
        wallet=wallet,
        health_factor=hf,
        debt_usd=debt,
        collateral_usd=collateral,
        close_factor=zero,
        repay_usd=zero,
        bonus_usd=zero,
        slippage_usd=zero,
        gas_usd=zero,
        net_profit_usd=zero,
        liquidatable=False,
        profitable=False,
        reason=reason,
    )


def rank(opportunities: list[LiquidationOpportunity]) -> list[LiquidationOpportunity]:
    """Profitable first, then by score descending, then wallet for stability.

    The wallet tie-break matters: without it two equally-ranked positions
    can swap places between runs, which makes a saved report impossible to
    diff against the previous one.
    """
    return sorted(
        opportunities,
        key=lambda o: (not o.profitable, -o.score, o.wallet),
    )
