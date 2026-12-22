"""Lognormal finishing probability primitives."""

from __future__ import annotations

import math

from floe.metrics.lognormal import LognormalPriceParams, lognormal, mass
from floe.pnl.grid import finite, is_real


def probability_of_finishing_above(price: float, params: LognormalPriceParams) -> float:
    """Probability that a lognormal price finishes strictly above `price`, N(d2)."""
    return mass(lognormal(params), finite(price, "price", 0.0), math.inf)


def probability_of_finishing_below(price: float, params: LognormalPriceParams) -> float:
    """Probability that a lognormal price finishes strictly below `price`, N(-d2)."""
    return mass(lognormal(params), 0.0, finite(price, "price", 0.0))


def probability_of_finishing_between(lower: float, upper: float, params: LognormalPriceParams) -> float:
    """Probability that a lognormal price finishes strictly between `lower` and `upper` (`upper` may be `math.inf`)."""
    low = finite(lower, "lower price", 0.0)
    if not is_real(upper) or math.isnan(upper) or not (float(upper) > low):  # type: ignore[arg-type]
        raise ValueError("Expected lower < upper")
    return mass(lognormal(params), low, float(upper))
