"""Terminal underlying price probability distributions and expected-move intervals."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math
import sys
from typing import Literal

from floe.blackscholes import normal_cdf
from floe.metrics.lognormal import LognormalPriceParams, lognormal, price_at, quantile_of
from floe.pnl.grid import MIN_POSITIVE_FLOAT, build_grid, coordinates, finite
from floe.pnl.types import PnLFloat64Array, PnLMarketContext, PnLPriceRange
from floe.price.implied import PriceDiagnostics, PricePoint, build_implied
from floe.statistics import normal_pdf
from floe.types import MILLISECONDS_PER_YEAR, NormalizedOption

PriceMarketContext = PnLMarketContext
PriceRange = PnLPriceRange
PriceModelKind = Literal["gaussian", "lognormal", "implied"]


@dataclass(frozen=True)
class PriceModel:
    """Selects a parametric (`gaussian` / `lognormal`) or option-`implied` distribution."""

    kind: PriceModelKind = "lognormal"
    drift: float | None = None
    call_options: Sequence[NormalizedOption] | None = None


@dataclass(frozen=True)
class PriceCurveOptions:
    """Inputs for `calculate_price_curve`."""

    evaluation_timestamp: int
    volatility: float | None = None
    model: PriceModel | None = None
    spots: Sequence[float] | PnLFloat64Array | None = None
    price_range: PriceRange | None = None


@dataclass(frozen=True)
class PriceInterval:
    """Equal-tail central probability interval."""

    lower: float
    upper: float
    probability: float


@dataclass(frozen=True)
class ExpectedMoves:
    """Central 1-sigma, 2-sigma, and 3-sigma intervals."""

    one_sigma: PriceInterval
    two_sigma: PriceInterval
    three_sigma: PriceInterval


@dataclass(frozen=True)
class PriceCurveResult:
    """Computed terminal density curve, moments, and expected-move intervals."""

    model: PriceModelKind
    current_spot: float
    as_of_timestamp: int
    evaluation_timestamp: int
    price_range: PriceRange
    points: list[PricePoint]
    mean: float
    median: float
    standard_deviation: float
    covered_probability: float
    expected_moves: ExpectedMoves
    volatility: float | None = None
    drift: float | None = None
    diagnostics: PriceDiagnostics | None = None


def calculate_price_curve(market: PriceMarketContext, options: PriceCurveOptions) -> PriceCurveResult:
    """Compute terminal price density per price unit, CDF, and expected-move intervals.

    Timestamps are epoch milliseconds; rates and volatilities are annualized decimals.
    """
    spot = finite(market.spot, "spot", MIN_POSITIVE_FLOAT)
    risk_free_rate = finite(market.risk_free_rate, "risk-free rate")
    eval_ts = finite(options.evaluation_timestamp, "evaluation_timestamp")
    as_of_ts = finite(market.as_of_timestamp, "as_of_timestamp")
    years = finite((eval_ts - as_of_ts) / MILLISECONDS_PER_YEAR, "time horizon (must be positive)", MIN_POSITIVE_FLOAT)

    if options.spots is not None and options.price_range is not None:
        raise ValueError("Choose spots or a price range")

    model = options.model
    diagnostics: PriceDiagnostics | None = None
    vol_out: float | None = None
    drift_out: float | None = None

    if model is not None and model.kind == "implied":
        if model.call_options is None:
            raise ValueError("Expected at least three call options")
        dist = build_implied(model.call_options, options.evaluation_timestamp, math.exp(risk_free_rate * years))
        model_kind: PriceModelKind = "implied"
        mean = dist.mean
        std_dev = dist.standard_deviation
        diagnostics = dist.diagnostics
        at = lambda z: dist.quantile(normal_cdf(z))
        sample = dist.sample
    else:
        kind = model.kind if model is not None else "lognormal"
        if kind not in ("gaussian", "lognormal"):
            raise ValueError("Unknown price model")
        model_kind = kind
        vol_out = finite(options.volatility, "volatility", MIN_POSITIVE_FLOAT)
        drift_out = finite(0.0 if (model is None or model.drift is None) else model.drift, "drift")
        if kind == "gaussian":
            mean = spot * (1.0 + drift_out * years)
            std_dev = spot * vol_out * math.sqrt(years)
            at = lambda z: mean + std_dev * z
            sample = lambda x: PricePoint(
                spot=x,
                density=normal_pdf((x - mean) / std_dev) / std_dev,
                cdf=normal_cdf((x - mean) / std_dev),
            )
        else:
            ln = lognormal(
                LognormalPriceParams(
                    spot=spot,
                    volatility=vol_out,
                    drift=drift_out,
                    risk_free_rate=risk_free_rate,
                    time_to_expiry=years,
                )
            )
            mean = ln.mean
            std_dev = ln.mean * math.sqrt(math.expm1(ln.deviation * ln.deviation))
            at = lambda z: price_at(ln, z)

            def sample(x: float) -> PricePoint:
                if x == 0.0:
                    return PricePoint(spot=x, density=0.0, cdf=0.0)
                z = quantile_of(ln, x)
                return PricePoint(spot=x, density=normal_pdf(z) / (x * ln.deviation), cdf=normal_cdf(z))

    finite(mean, "mean")
    finite(std_dev, "standard deviation", MIN_POSITIVE_FLOAT)

    def interval(z: float) -> PriceInterval:
        return PriceInterval(
            lower=finite(at(-z), "lower quantile"),
            upper=finite(at(z), "upper quantile"),
            probability=1.0 - 2.0 * normal_cdf(-z),
        )

    expected_moves = ExpectedMoves(one_sigma=interval(1.0), two_sigma=interval(2.0), three_sigma=interval(3.0))

    if options.spots is not None:
        xs = coordinates(options.spots, "spots", 0.0)
    elif options.price_range is not None:
        xs = build_grid(options.price_range)
    elif model_kind == "implied":
        assert diagnostics is not None
        xs = build_grid(PriceRange(min=diagnostics.min_strike, max=diagnostics.max_strike, points=500))
    else:
        xs = build_grid(
            PriceRange(
                min=max(0.0, expected_moves.three_sigma.lower),
                max=max(spot * sys.float_info.epsilon, expected_moves.three_sigma.upper),
                points=500,
            )
        )

    points = [sample(x) for x in xs]
    return PriceCurveResult(
        model=model_kind,
        current_spot=spot,
        as_of_timestamp=market.as_of_timestamp,
        evaluation_timestamp=options.evaluation_timestamp,
        price_range=PriceRange(min=xs[0], max=xs[-1], points=len(xs)),
        points=points,
        mean=mean,
        median=at(0.0),
        standard_deviation=std_dev,
        covered_probability=points[-1].cdf - points[0].cdf,
        expected_moves=expected_moves,
        volatility=vol_out,
        drift=drift_out,
        diagnostics=diagnostics,
    )


__all__ = [
    "ExpectedMoves",
    "PriceCurveOptions",
    "PriceCurveResult",
    "PriceDiagnostics",
    "PriceInterval",
    "PriceMarketContext",
    "PriceModel",
    "PriceModelKind",
    "PricePoint",
    "PriceRange",
    "calculate_price_curve",
]
