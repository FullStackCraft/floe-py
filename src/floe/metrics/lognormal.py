"""Lognormal horizon price distribution helpers."""

from __future__ import annotations

from dataclasses import dataclass
import math

from floe.blackscholes import normal_cdf
from floe.pnl.grid import finite


@dataclass(frozen=True)
class LognormalPriceParams:
    """Parameters of a lognormal underlying price at a future horizon."""

    spot: float
    volatility: float
    time_to_expiry: float
    risk_free_rate: float
    dividend_yield: float = 0.0
    drift: float | None = None


@dataclass(frozen=True)
class Lognormal:
    """S_T = mean * exp(deviation * Z - deviation^2 / 2) with Z standard normal."""

    mean: float
    deviation: float


def lognormal(params: LognormalPriceParams) -> Lognormal:
    spot = finite(params.spot, "spot", 0.0)
    vol = finite(params.volatility, "volatility", 0.0)
    years = finite(params.time_to_expiry, "time to expiry", 0.0)
    rate = finite(params.risk_free_rate, "interest rate")
    div_yield = finite(params.dividend_yield if params.dividend_yield is not None else 0.0, "dividend yield")
    drift = rate - div_yield if params.drift is None else finite(params.drift, "drift")
    try:
        mean = spot * math.exp(drift * years)
    except OverflowError as exc:
        raise ValueError("Price distribution overflow") from exc
    deviation = vol * math.sqrt(years)
    if not math.isfinite(mean) or not math.isfinite(deviation):
        raise ValueError("Price distribution overflow")
    return Lognormal(mean=mean, deviation=deviation)


def _band(a: float, b: float) -> float:
    if b >= 0.0:
        return normal_cdf(-b) - normal_cdf(-a)
    if a <= 0.0:
        return normal_cdf(a) - normal_cdf(b)
    return 1.0 - normal_cdf(-a) - normal_cdf(b)


def _level(d: Lognormal, k: float, shift: float) -> float:
    if k <= 0.0:
        return math.inf
    if k == math.inf:
        return -math.inf
    return math.log(d.mean / k) / d.deviation + shift


def _within(x: float, lower: float, upper: float) -> bool:
    return (lower <= 0.0 or x > lower) and x < upper


def mass(d: Lognormal, lower: float, upper: float) -> float:
    """P(lower < S_T < upper), where `upper` may be `math.inf`."""
    if not (upper > lower):
        return 0.0
    if d.deviation == 0.0 or d.mean == 0.0:
        return 1.0 if _within(d.mean, lower, upper) else 0.0
    half = d.deviation / 2.0
    return _band(_level(d, lower, -half), _level(d, upper, -half))


def partial_mean(d: Lognormal, lower: float, upper: float) -> float:
    """E[S_T * 1{lower < S_T < upper}]."""
    if not (upper > lower):
        return 0.0
    if d.deviation == 0.0 or d.mean == 0.0:
        return d.mean if _within(d.mean, lower, upper) else 0.0
    half = d.deviation / 2.0
    return d.mean * _band(_level(d, lower, half), _level(d, upper, half))


def price_at(d: Lognormal, z: float) -> float:
    return d.mean * math.exp(d.deviation * z - (d.deviation * d.deviation) / 2.0)


def quantile_of(d: Lognormal, price: float) -> float:
    return (math.log(price / d.mean) + (d.deviation * d.deviation) / 2.0) / d.deviation
