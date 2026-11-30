"""Paper-trading simulation layer.

This package is deliberately execution-free: it never connects to a wallet,
never signs a transaction, and never talks to a node. It exists to measure
whether a strategy has earned the right to be considered for live execution.

The loop is three steps, and the order is the point:

1. ``predictions`` records a claim about an opportunity, before the outcome.
2. ``settlement`` re-checks that claim later and decides what actually happened.
3. ``ledger`` records the trade, credited at the *observed* profit only.
"""

from paper.ledger import PaperLedger, PaperTrade
from paper.gate import GraduationGate, GateCriteria, GateResult
from paper.predictions import (
    Prediction,
    PredictionLedger,
    PredictionState,
    Observation,
)
from paper.settlement import record_predictions, resolve, settle_pending, to_trade

__all__ = [
    "PaperLedger",
    "PaperTrade",
    "GraduationGate",
    "GateCriteria",
    "GateResult",
    "Prediction",
    "PredictionLedger",
    "PredictionState",
    "Observation",
    "record_predictions",
    "resolve",
    "settle_pending",
    "to_trade",
]
