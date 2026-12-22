"""Position-level probability of profit, expected value, Kelly fraction, and bounds."""

from __future__ import annotations

from dataclasses import dataclass
import math

from floe.blackscholes import intrinsic_value
from floe.metrics.lognormal import (
    Lognormal,
    LognormalPriceParams,
    lognormal,
    mass,
    partial_mean,
    price_at,
    quantile_of,
)
from floe.metrics.returns import kelly_fraction
from floe.pnl.breakeven import numerical_roots
from floe.pnl.grid import finite, sorted_unique
from floe.pnl.payoff import expiration_payoff
from floe.pnl.types import (
    PnLBound,
    PnLBreakEvenMethod,
    PnLGreeks,
    PnLMarketContext,
    PnLOptionLeg,
    PnLOutputOptions,
    PnLPoint,
    PnLPosition,
    PnLRegion,
    PnLScenario,
)
from floe.pnl.valuation import Valuation
from floe.types import MILLISECONDS_PER_DAY, MILLISECONDS_PER_YEAR


@dataclass
class PositionMetricsOptions(PnLScenario):
    """Scenario and price-distribution overrides for `calculate_position_metrics`."""

    volatility: float | None = None
    drift: float | None = None


@dataclass
class PositionMetrics:
    """Position-level trade metrics evaluated at the earliest expiration."""

    total_entry_cost: float
    horizon_timestamp: int | None
    days_to_expiration: float | None
    method: PnLBreakEvenMethod
    max_profit: PnLBound
    max_loss: PnLBound
    break_evens: list[float]
    profit_regions: list[PnLRegion]
    volatility: float | None
    drift: float
    probability_of_profit: float | None
    expected_value: float | None
    average_profit: float | None
    average_loss: float | None
    reward_to_risk_ratio: float | None
    kelly_fraction: float | None
    greeks: PnLGreeks


def _bound_ratio(profit: PnLBound, loss: PnLBound) -> float | None:
    if (
        profit.kind == "finite"
        and loss.kind == "finite"
        and profit.amount is not None
        and loss.amount is not None
        and loss.amount > 0.0
    ):
        return profit.amount / loss.amount
    return None


def _add_region(regions: list[PnLRegion], min_val: float, max_val: float | None) -> None:
    if regions and regions[-1].max == min_val:
        regions[-1].max = max_val
    else:
        regions.append(PnLRegion(min=min_val, max=max_val))


def _outcomes(
    win: float,
    lose: float,
    gain: float,
    loss: float,
    top: PnLBound,
    bottom: PnLBound,
) -> tuple[float, float, float | None, float | None, float | None, float | None]:
    win = min(1.0, max(0.0, win))
    lose = min(1.0, max(0.0, lose))
    avg_profit = gain / win if win > 0.0 else None
    avg_loss = -loss / lose if lose > 0.0 else None
    kelly = (
        kelly_fraction(win / (win + lose), avg_profit / avg_loss)
        if avg_profit is not None and avg_loss is not None and avg_profit > 0.0 and avg_loss > 0.0
        else None
    )
    return win, gain + loss, avg_profit, avg_loss, _bound_ratio(top, bottom), kelly


def _certain(pnl_val: float, top: PnLBound, bottom: PnLBound):
    return _outcomes(
        1.0 if pnl_val > 0.0 else 0.0,
        1.0 if pnl_val < 0.0 else 0.0,
        max(pnl_val, 0.0),
        min(pnl_val, 0.0),
        top,
        bottom,
    )


def _analytic(v: Valuation, d: Lognormal):
    payoff = expiration_payoff(v.legs, v.fees)
    max_profit = PnLBound(kind=payoff.statistics.max_profit.kind, amount=payoff.statistics.max_profit.amount)
    max_loss = PnLBound(kind=payoff.statistics.max_loss.kind, amount=payoff.statistics.max_loss.amount)
    profit_regions: list[PnLRegion] = []
    for piece in payoff.pieces:
        if piece.sign > 0:
            _add_region(profit_regions, piece.min, piece.max)

    if d.deviation == 0.0 or d.mean == 0.0:
        x = d.mean
        chosen = next(p for p in payoff.pieces if x >= p.min and (p.max is None or x <= p.max))
        res = _certain(chosen.intercept + chosen.slope * x, max_profit, max_loss)
    else:
        win = lose = gain = loss = 0.0
        for piece in payoff.pieces:
            if piece.sign == 0:
                continue
            upper = piece.max if piece.max is not None else math.inf
            p = mass(d, piece.min, upper)
            e = piece.intercept * p + piece.slope * partial_mean(d, piece.min, upper)
            if piece.sign > 0:
                win += p
                gain += e
            else:
                lose += p
                loss += e
        res = _outcomes(win, lose, gain, loss, max_profit, max_loss)

    return "analytic", max_profit, max_loss, list(payoff.roots.prices), profit_regions, res


_RANGE = 8.0
_STEPS = 400
_INV_SQRT_2PI = 1.0 / math.sqrt(2.0 * math.pi)


def _density(z: float) -> float:
    return math.exp((-z * z) / 2.0) * _INV_SQRT_2PI


def _numerical(v: Valuation, scenario: PnLScenario, horizon: int, d: Lognormal):
    front = v.compile(
        PnLScenario(
            spot=scenario.spot,
            evaluation_timestamp=horizon,
            volatility_shift=scenario.volatility_shift,
            volatility_model=scenario.volatility_model,
            volatility_resolver=scenario.volatility_resolver,
        )
    )
    cache: dict[float, float] = {}
    bd_flags = PnLOutputOptions(include_leg_breakdown=True)

    def value_fn(spot: float) -> float:
        cached = cache.get(spot)
        if cached is not None:
            return cached
        pt = front.point(spot, bd_flags)
        pnl_val = pt.pnl
        assert pt.legs is not None
        for leg_res in pt.legs:
            src = v.legs[leg_res.leg_index]
            if src.type != "option" or not leg_res.time_to_expiry:
                continue
            assert isinstance(src, PnLOptionLeg)
            floor = intrinsic_value(spot, src.strike, src.option_type)
            if floor > leg_res.theoretical_price:
                mult = src.multiplier if src.multiplier is not None else 100.0
                pnl_val += src.quantity * mult * (floor - leg_res.theoretical_price)
        cache[spot] = pnl_val
        return pnl_val

    slope = 0.0
    scale = 0.0
    for leg in v.legs:
        units = leg.quantity if leg.type == "stock" else leg.quantity * (leg.multiplier if leg.multiplier is not None else 100.0)
        scale += abs(units)
        if leg.type == "stock" or leg.option_type == "call":
            slope += units
    if abs(slope) <= 1e-12 * scale:
        slope = 0.0

    low, high = v.strikes[0], v.strikes[-1]
    zs = [-_RANGE + (2.0 * _RANGE * i) / _STEPS for i in range(_STEPS + 1)] if d.deviation > 0.0 else []
    far = max(20.0 * max(high, d.mean), 2.0 * price_at(d, _RANGE) if zs else 0.0)
    prices = [
        x
        for x in sorted_unique([
            0.0,
            far,
            d.mean,
            *v.strikes,
            *((low / 4.0) * math.pow((16.0 * high) / low, i / 200.0) for i in range(201)),
            *(price_at(d, z) for z in zs),
        ])
        if x <= far
    ]

    top = -math.inf
    bottom = math.inf
    for x in prices:
        y = value_fn(x)
        if y > top:
            top = y
        if y < bottom:
            bottom = y

    max_profit = PnLBound(kind="unlimited") if slope > 0.0 else PnLBound(kind="finite", amount=max(0.0, top))
    max_loss = PnLBound(kind="unlimited") if slope < 0.0 else PnLBound(kind="finite", amount=max(0.0, -bottom))

    roots = numerical_roots(value_fn, 0.0, far, prices)
    edges = [0.0, *roots.prices, math.inf]
    profit_regions: list[PnLRegion] = []
    win = lose = 0.0
    for i in range(len(edges) - 1):
        a, b = edges[i], edges[i + 1]
        y = value_fn(max(far, 2.0 * a) if b == math.inf else (a + b) / 2.0)
        sgn = 1 if y > 0.0 else (-1 if y < 0.0 else ((1 if slope > 0.0 else (-1 if slope < 0.0 else 0)) if b == math.inf else 0))
        if sgn > 0:
            win += mass(d, a, b)
            _add_region(profit_regions, a, None if b == math.inf else b)
        elif sgn < 0:
            lose += mass(d, a, b)

    if d.deviation == 0.0 or d.mean == 0.0:
        res = _certain(value_fn(d.mean), max_profit, max_loss)
    else:
        nodes = [
            z
            for z in sorted_unique([
                *zs,
                *(quantile_of(d, x) for x in (*roots.prices, *v.strikes) if x > 0.0),
            ])
            if -_RANGE <= z <= _RANGE
        ]

        def weighted(z: float) -> tuple[float, float]:
            y = value_fn(price_at(d, z))
            w = _density(z)
            return max(y, 0.0) * w, min(y, 0.0) * w

        gain = loss = 0.0
        left = weighted(nodes[0])
        for i in range(1, len(nodes)):
            mid = weighted((nodes[i - 1] + nodes[i]) / 2.0)
            right = weighted(nodes[i])
            h = (nodes[i] - nodes[i - 1]) / 6.0
            gain += h * (left[0] + 4.0 * mid[0] + right[0])
            loss += h * (left[1] + 4.0 * mid[1] + right[1])
            left = right
        res = _outcomes(win, lose, gain, loss, max_profit, max_loss)

    return "numerical", max_profit, max_loss, roots.prices, profit_regions, res


def _horizon_volatility(v: Valuation, point: PnLPoint, horizon: int) -> float:
    total = 0.0
    count = 0
    assert point.legs is not None
    for leg_res in point.legs:
        src = v.legs[leg_res.leg_index]
        if src.type == "option" and src.expiration_timestamp == horizon and leg_res.implied_volatility is not None:
            total += leg_res.implied_volatility
            count += 1
    return total / count if count else 0.0


def calculate_position_metrics(
    position: PnLPosition,
    market: PnLMarketContext,
    options: PositionMetricsOptions | PnLScenario | None = None,
) -> PositionMetrics:
    """Compute POP, EV, conditional average win/loss, Kelly fraction, reward-to-risk, and Greeks."""
    if options is None:
        opts = PositionMetricsOptions()
    elif isinstance(options, PositionMetricsOptions):
        opts = options
    else:
        opts = PositionMetricsOptions(
            spot=options.spot,
            evaluation_timestamp=options.evaluation_timestamp,
            volatility_shift=options.volatility_shift,
            volatility_model=options.volatility_model,
            volatility_resolver=options.volatility_resolver,
        )

    v = Valuation(position, market)
    slice_obj = v.compile(opts)
    spot = finite(opts.spot if opts.spot is not None else v.market.spot, "spot", 0.0)
    now = slice_obj.metadata.evaluation_timestamp
    point = slice_obj.point(spot, PnLOutputOptions(include_greeks=True, include_leg_breakdown=True))
    assert point.greeks is not None

    drift = (
        v.market.risk_free_rate - v.market.dividend_yield
        if opts.drift is None
        else finite(opts.drift, "drift")
    )
    horizon = v.earliest

    if horizon is None:
        payoff = expiration_payoff(v.legs, v.fees)
        max_profit = PnLBound(kind=payoff.statistics.max_profit.kind, amount=payoff.statistics.max_profit.amount)
        max_loss = PnLBound(kind=payoff.statistics.max_loss.kind, amount=payoff.statistics.max_loss.amount)
        profit_regions: list[PnLRegion] = []
        for piece in payoff.pieces:
            if piece.sign > 0:
                _add_region(profit_regions, piece.min, piece.max)
        return PositionMetrics(
            total_entry_cost=v.total_entry_cost,
            horizon_timestamp=None,
            days_to_expiration=None,
            method="analytic",
            max_profit=max_profit,
            max_loss=max_loss,
            break_evens=list(payoff.roots.prices),
            profit_regions=profit_regions,
            volatility=None,
            drift=drift,
            probability_of_profit=None,
            expected_value=None,
            average_profit=None,
            average_loss=None,
            reward_to_risk_ratio=_bound_ratio(max_profit, max_loss),
            kelly_fraction=None,
            greeks=point.greeks,
        )

    vol = (
        _horizon_volatility(v, point, horizon)
        if opts.volatility is None
        else finite(opts.volatility, "volatility", 0.0)
    )
    d = lognormal(
        LognormalPriceParams(
            spot=spot,
            volatility=vol,
            time_to_expiry=(horizon - now) / MILLISECONDS_PER_YEAR,
            risk_free_rate=v.market.risk_free_rate,
            dividend_yield=v.market.dividend_yield,
            drift=drift,
        )
    )

    method, max_profit, max_loss, break_evens, profit_regions, (pop, ev, avg_w, avg_l, rr, kelly) = (
        _analytic(v, d) if v.horizon == "expiration" else _numerical(v, opts, horizon, d)
    )

    return PositionMetrics(
        total_entry_cost=v.total_entry_cost,
        horizon_timestamp=horizon,
        days_to_expiration=(horizon - now) / MILLISECONDS_PER_DAY,
        method=method,  # type: ignore[arg-type]
        max_profit=max_profit,
        max_loss=max_loss,
        break_evens=break_evens,
        profit_regions=profit_regions,
        volatility=vol,
        drift=drift,
        probability_of_profit=pop,
        expected_value=ev,
        average_profit=avg_w,
        average_loss=avg_l,
        reward_to_risk_ratio=rr,
        kelly_fraction=kelly,
        greeks=point.greeks,
    )
