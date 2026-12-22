"""Trade metrics, lognormal probabilities, return primitives, and Reg T margin."""

from __future__ import annotations

from floe.metrics.lognormal import LognormalPriceParams
from floe.metrics.margin import (
    ExerciseStyle,
    MarginAccount,
    MarginComponent,
    MarginOptions,
    MarginRequirement,
    MarginRule,
    calculate_margin_requirement,
)
from floe.metrics.position import (
    PositionMetrics,
    PositionMetricsOptions,
    calculate_position_metrics,
)
from floe.metrics.probability import (
    probability_of_finishing_above,
    probability_of_finishing_below,
    probability_of_finishing_between,
)
from floe.metrics.returns import (
    AnnualizedReturnOptions,
    CompoundingMode,
    annualized_return,
    kelly_fraction,
    reward_to_risk_ratio,
)

__all__ = [
    "AnnualizedReturnOptions",
    "CompoundingMode",
    "ExerciseStyle",
    "LognormalPriceParams",
    "MarginAccount",
    "MarginComponent",
    "MarginOptions",
    "MarginRequirement",
    "MarginRule",
    "PositionMetrics",
    "PositionMetricsOptions",
    "annualized_return",
    "calculate_margin_requirement",
    "calculate_position_metrics",
    "kelly_fraction",
    "probability_of_finishing_above",
    "probability_of_finishing_below",
    "probability_of_finishing_between",
    "reward_to_risk_ratio",
]
