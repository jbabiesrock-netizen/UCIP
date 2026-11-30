"""Paper-to-live graduation gate.

The gate is the answer to "why am I still in paper mode?". Paper mode ends
when, and only when, a written set of measurable criteria is satisfied. Until
then the answer is not "I feel ready" - it is a list of failing checks.

The gate never grants execution. It returns a verdict that a human must act
on. Live execution remains a separate, deliberate step.
"""

from __future__ import annotations

from dataclasses import dataclass, field, asdict


@dataclass(frozen=True)
class GateCriteria:
    """Thresholds a paper-trading run must satisfy to graduate."""

    min_days: int = 14
    min_trades: int = 100
    min_win_rate: float = 0.55
    min_net_profit: float = 0.0
    max_drawdown: float = 0.15
    max_failed_ratio: float = 0.10
    min_strategies: int = 1

    def __post_init__(self) -> None:
        if self.min_days < 0 or self.min_trades < 0:
            raise ValueError("min_days and min_trades must be non-negative")
        for name in ("min_win_rate", "max_drawdown", "max_failed_ratio"):
            value = getattr(self, name)
            if not 0.0 <= value <= 1.0:
                raise ValueError(f"{name} must be between 0 and 1, got {value}")


@dataclass
class GateCheck:
    name: str
    passed: bool
    actual: float
    required: float
    comparison: str
    detail: str = ""

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class GateResult:
    passed: bool
    checks: list[GateCheck] = field(default_factory=list)
    metrics: dict = field(default_factory=dict)

    @property
    def failures(self) -> list[GateCheck]:
        return [c for c in self.checks if not c.passed]

    def summary(self) -> str:
        lines = [
            "PAPER-TRADING GRADUATION GATE",
            "=" * 60,
            f"Verdict: {'PASS - eligible for review' if self.passed else 'NOT YET'}",
            "-" * 60,
        ]
        for check in self.checks:
            mark = "PASS" if check.passed else "FAIL"
            lines.append(
                f"[{mark}] {check.name}: {check.actual:.4g} "
                f"({check.comparison} {check.required:.4g})"
            )
        if self.failures:
            lines.append("-" * 60)
            lines.append(f"{len(self.failures)} criterion(s) still failing.")
            lines.append(
                "Keep paper trading. A pass here is permission to review, "
                "not permission to trade live."
            )
        else:
            lines.append("-" * 60)
            lines.append(
                "All criteria met. Next step is a human review of the strategy "
                "and a staged shadow-mode run. Live execution is still a "
                "separate decision."
            )
        return "\n".join(lines)


class GraduationGate:
    """Evaluates ledger metrics against a set of criteria."""

    def __init__(self, criteria: GateCriteria | None = None):
        self.criteria = criteria or GateCriteria()

    def evaluate(self, metrics: dict) -> GateResult:
        c = self.criteria
        checks = [
            GateCheck(
                "Days of paper trading",
                metrics.get("days_covered", 0) >= c.min_days,
                float(metrics.get("days_covered", 0)),
                float(c.min_days),
                ">=",
            ),
            GateCheck(
                "Executed paper trades",
                metrics.get("total_trades", 0) >= c.min_trades,
                float(metrics.get("total_trades", 0)),
                float(c.min_trades),
                ">=",
            ),
            GateCheck(
                "Win rate",
                metrics.get("win_rate", 0.0) >= c.min_win_rate,
                float(metrics.get("win_rate", 0.0)),
                c.min_win_rate,
                ">=",
            ),
            GateCheck(
                "Net profit after gas",
                metrics.get("gross_net_profit", 0.0) > c.min_net_profit,
                float(metrics.get("gross_net_profit", 0.0)),
                c.min_net_profit,
                ">",
            ),
            GateCheck(
                "Max drawdown",
                metrics.get("max_drawdown", 1.0) <= c.max_drawdown,
                float(metrics.get("max_drawdown", 1.0)),
                c.max_drawdown,
                "<=",
            ),
            GateCheck(
                "Failed-trade ratio",
                metrics.get("failed_ratio", 1.0) <= c.max_failed_ratio,
                float(metrics.get("failed_ratio", 1.0)),
                c.max_failed_ratio,
                "<=",
            ),
            GateCheck(
                "Distinct strategies tested",
                len(metrics.get("strategies", [])) >= c.min_strategies,
                float(len(metrics.get("strategies", []))),
                float(c.min_strategies),
                ">=",
            ),
        ]
        return GateResult(
            passed=all(check.passed for check in checks),
            checks=checks,
            metrics=dict(metrics),
        )
