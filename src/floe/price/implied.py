"""Continuous, piecewise-linear Breeden-Litzenberger implied density estimator."""

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass
import math

from floe.pnl.grid import MIN_POSITIVE_FLOAT, finite
from floe.types import NormalizedOption


@dataclass(frozen=True)
class PriceDiagnostics:
    """Diagnostics reported by the Breeden-Litzenberger implied price curve."""

    raw_mass: float
    clipped_strikes: int
    min_strike: float
    max_strike: float


@dataclass(frozen=True)
class PricePoint:
    """Terminal probability density per price unit and CDF at one underlying price."""

    spot: float
    density: float
    cdf: float


class ImpliedDistribution:
    """Piecewise-linear terminal density estimated from European call quotes."""

    def __init__(
        self,
        strikes: list[float],
        density: list[float],
        cumulative: list[float],
        mean: float,
        standard_deviation: float,
        diagnostics: PriceDiagnostics,
    ) -> None:
        self._strikes = strikes
        self._density = density
        self._cumulative = cumulative
        self.mean = mean
        self.standard_deviation = standard_deviation
        self.diagnostics = diagnostics

    def sample(self, spot: float) -> PricePoint:
        strikes = self._strikes
        density = self._density
        cumulative = self._cumulative
        last = len(strikes) - 1
        if spot <= strikes[0]:
            return PricePoint(spot=spot, density=0.0, cdf=0.0)
        if spot >= strikes[last]:
            return PricePoint(spot=spot, density=0.0, cdf=1.0)
        lo, hi = 0, last
        while hi - lo > 1:
            mid = (lo + hi) // 2
            if strikes[mid] <= spot:
                lo = mid
            else:
                hi = mid
        dx = spot - strikes[lo]
        t = dx / (strikes[hi] - strikes[lo])
        value = (1.0 - t) * density[lo] + t * density[hi]
        cdf = min(cumulative[hi], cumulative[lo] + (dx * (density[lo] + value)) / 2.0)
        return PricePoint(spot=spot, density=value, cdf=cdf)

    def quantile(self, p: float) -> float:
        lo = self._strikes[0]
        hi = self._strikes[-1]
        for _ in range(64):
            mid = lo + (hi - lo) / 2.0
            if self.sample(mid).cdf < p:
                lo = mid
            else:
                hi = mid
        return hi


def build_implied(
    calls: Sequence[NormalizedOption],
    expiry: int,
    discount_inverse: float,
) -> ImpliedDistribution:
    if not isinstance(calls, Sequence) or isinstance(calls, (str, bytes)) or len(calls) < 3:
        raise ValueError("Expected at least three call options")
    chain = sorted(calls, key=lambda c: c.strike)
    strikes = [finite(c.strike, "strike", MIN_POSITIVE_FLOAT) for c in chain]
    mids: list[float] = []
    underlying = chain[0].underlying
    for i, c in enumerate(chain):
        if c.option_type != "call" or c.underlying != underlying or c.expiration_timestamp != expiry:
            raise ValueError("Expected calls on one underlying matching evaluation_timestamp")
        if i > 0 and strikes[i] == strikes[i - 1]:
            raise ValueError("Expected distinct strikes")
        bid = finite(c.bid, "bid", 0.0)
        ask = finite(c.ask, "ask", max(bid, MIN_POSITIVE_FLOAT))
        mids.append(bid + (ask - bid) / 2.0)

    last = len(strikes) - 1
    clipped_strikes = 0
    density = [0.0] * len(strikes)
    for i in range(1, last):
        x = strikes[i]
        right = (mids[i + 1] - mids[i]) / (strikes[i + 1] - x)
        left = (mids[i] - mids[i - 1]) / (x - strikes[i - 1])
        curvature = (2.0 * (right - left)) / (strikes[i + 1] - strikes[i - 1])
        if curvature < 0.0:
            clipped_strikes += 1
        density[i] = max(0.0, curvature) * discount_inverse

    cumulative = [0.0]
    for i in range(last):
        cumulative.append(
            cumulative[i] + ((strikes[i + 1] - strikes[i]) * (density[i] + density[i + 1])) / 2.0
        )

    raw_mass = finite(cumulative[last], "implied probability mass", MIN_POSITIVE_FLOAT)
    density = [v / raw_mass for v in density]
    cumulative = [v / raw_mass for v in cumulative]

    def moment(center: float, k: int) -> float:
        total = 0.0
        for i in range(last):
            a = strikes[i] - center
            b = strikes[i + 1] - center
            h = strikes[i + 1] - strikes[i]
            l = density[i]
            r = density[i + 1]
            if k == 1:
                total += (h * (l * (2.0 * a + b) + r * (a + 2.0 * b))) / 6.0
            else:
                total += (
                    h * (l * (3.0 * a * a + 2.0 * a * b + b * b) + r * (a * a + 2.0 * a * b + 3.0 * b * b))
                ) / 12.0
        return total

    mean = moment(0.0, 1)
    std_dev = math.sqrt(moment(mean, 2))
    return ImpliedDistribution(
        strikes=strikes,
        density=density,
        cumulative=cumulative,
        mean=mean,
        standard_deviation=std_dev,
        diagnostics=PriceDiagnostics(
            raw_mass=raw_mass,
            clipped_strikes=clipped_strikes,
            min_strike=strikes[0],
            max_strike=strikes[last],
        ),
    )
