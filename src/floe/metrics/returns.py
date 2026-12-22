"""Textbook return, reward-to-risk, and Kelly sizing primitives."""

from __future__ import annotations

from dataclasses import dataclass
import math
from typing import Literal

from floe.pnl.grid import MIN_POSITIVE_FLOAT, finite, is_real
from floe.types import DAYS_PER_YEAR

CompoundingMode = Literal["simple", "compound"]


def reward_to_risk_ratio(profit: float, loss: float) -> float:
    """Potential profit per unit of potential loss (`profit / loss`)."""
    p = finite(profit, "profit")
    l = finite(loss, "loss", MIN_POSITIVE_FLOAT)
    return p / l


def kelly_fraction(probability: float, payoff_ratio: float) -> float:
    """Kelly criterion `f* = p - (1 - p) / b` (`payoff_ratio` may be `math.inf`)."""
    if not is_real(probability) or math.isnan(probability) or not (0.0 <= float(probability) <= 1.0):  # type: ignore[arg-type]
        raise ValueError("Invalid probability")
    if not is_real(payoff_ratio) or math.isnan(payoff_ratio) or not (float(payoff_ratio) > 0.0):  # type: ignore[arg-type]
        raise ValueError("Invalid payoff ratio")
    p = float(probability)
    b = float(payoff_ratio)
    return p if math.isinf(b) else p - (1.0 - p) / b


@dataclass(frozen=True)
class AnnualizedReturnOptions:
    """Options for `annualized_return`."""

    compounding: CompoundingMode = "simple"
    days_per_year: float = DAYS_PER_YEAR


def annualized_return(
    period_return: float,
    days: float,
    options: AnnualizedReturnOptions | None = None,
) -> float:
    """Annualize a return earned over `days` (`'simple'` or `'compound'`)."""
    compounding = options.compounding if options is not None else "simple"
    dpy_raw = options.days_per_year if options is not None else DAYS_PER_YEAR

    if compounding not in ("simple", "compound"):
        raise ValueError("Invalid compounding")

    r = finite(period_return, "return", -1.0 if compounding == "compound" else -math.inf)
    d = finite(days, "days", MIN_POSITIVE_FLOAT)
    dpy = finite(dpy_raw, "days per year", MIN_POSITIVE_FLOAT)

    if compounding == "simple":
        result = (r * dpy) / d
    elif r == -1.0:
        result = -1.0
    else:
        try:
            result = math.pow(1.0 + r, dpy / d) - 1.0
        except OverflowError as exc:
            raise ValueError("Annualized return overflow") from exc

    if not math.isfinite(result):
        raise ValueError("Annualized return overflow")
    return result
