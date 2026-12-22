"""Unit tests for floe.metrics (returns, probabilities, position metrics, and Reg T margin)."""

from __future__ import annotations

import datetime as dt
import math
import pytest

from floe import (
    MILLISECONDS_PER_DAY,
    MILLISECONDS_PER_YEAR,
    AnnualizedReturnOptions,
    BlackScholesParams,
    LognormalPriceParams,
    MarginComponent,
    MarginOptions,
    PnLBound,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    PnLRegion,
    PnLStockLeg,
    PositionMetricsOptions,
    annualized_return,
    black_scholes,
    calculate_margin_requirement,
    calculate_pnl,
    calculate_position_metrics,
    kelly_fraction,
    probability_of_finishing_above,
    probability_of_finishing_below,
    probability_of_finishing_between,
    reward_to_risk_ratio,
)
from floe.metrics.margin import _add_utc_months


def test_returns_and_kelly_primitives():
    ratio = reward_to_risk_ratio(200, 1000)
    assert ratio == pytest.approx(0.2, abs=1e-15)
    assert kelly_fraction(0.7, ratio) == pytest.approx(-0.8, abs=1e-12)
    assert annualized_return(ratio, 30) == pytest.approx(2.4333333333333, abs=1e-10)

    spread = reward_to_risk_ratio(250, 1750)
    assert kelly_fraction(0.6, spread) == pytest.approx(-2.2, abs=1e-12)
    assert annualized_return(spread, 45) == pytest.approx(1.15873015873, abs=1e-10)

    assert kelly_fraction(0.55, 1) == pytest.approx(0.1, abs=1e-12)
    assert kelly_fraction(0.4, math.inf) == 0.4

    assert annualized_return(0.01, 7, AnnualizedReturnOptions(compounding="compound")) == pytest.approx(math.pow(1.01, 365 / 7) - 1, abs=1e-12)
    assert annualized_return(-1, 30, AnnualizedReturnOptions(compounding="compound")) == -1.0
    assert annualized_return(0.1, 252, AnnualizedReturnOptions(days_per_year=252)) == pytest.approx(0.1, abs=1e-15)

    for bad in (
        lambda: reward_to_risk_ratio(100, 0),
        lambda: reward_to_risk_ratio(math.nan, 1),
        lambda: kelly_fraction(1.1, 1),
        lambda: kelly_fraction(math.nan, 1),
        lambda: kelly_fraction(0.5, 0),
        lambda: annualized_return(0.1, 0),
        lambda: annualized_return(-1.5, 30, AnnualizedReturnOptions(compounding="compound")),
        lambda: annualized_return(5, 1e-300, AnnualizedReturnOptions(compounding="compound")),
        lambda: annualized_return(0.1, 30, AnnualizedReturnOptions(compounding="monthly")),  # type: ignore[arg-type]
    ):
        with pytest.raises(ValueError):
            bad()


def test_lognormal_probabilities():
    base = LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=1.0, risk_free_rate=0.05)
    assert probability_of_finishing_above(100, base) == pytest.approx(0.5596176923702425, abs=1e-13)
    assert probability_of_finishing_above(100, LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=1.0, risk_free_rate=0.05, drift=0.1)) == pytest.approx(0.6554217416103241, abs=1e-13)

    with_yield = LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=1.0, risk_free_rate=0.05, dividend_yield=0.02)
    assert probability_of_finishing_between(90, 110, with_yield) == pytest.approx(0.3831103524010947, abs=1e-13)
    assert probability_of_finishing_below(95, with_yield) == pytest.approx(0.3796247519959931, abs=1e-13)
    assert probability_of_finishing_above(95, with_yield) + probability_of_finishing_below(95, with_yield) == pytest.approx(1.0, abs=1e-14)
    assert probability_of_finishing_between(0, math.inf, with_yield) == pytest.approx(1.0, abs=1e-14)

    # Discounted strike slope of call price
    p_slope = LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=0.5, risk_free_rate=0.05, dividend_yield=0.01)
    call = lambda k: black_scholes(BlackScholesParams(spot=100, strike=k, volatility=0.2, time_to_expiry=0.5, risk_free_rate=0.05, dividend_yield=0.01, option_type="call"))
    h = 1e-3
    slope = ((call(105 - h) - call(105 + h)) / (2 * h)) * math.exp(0.05 * 0.5)
    assert probability_of_finishing_above(105, p_slope) == pytest.approx(slope, abs=1e-7)

    # Tails & deterministic limits
    tail = probability_of_finishing_above(1000, base)
    assert 0 < tail < 1e-25
    assert probability_of_finishing_between(1000, 1001, base) > 0

    expired = LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=0.0, risk_free_rate=0.05)
    assert probability_of_finishing_above(99, expired) == 1.0
    assert probability_of_finishing_above(100, expired) == 0.0
    assert probability_of_finishing_below(100, expired) == 0.0
    assert probability_of_finishing_above(105, LognormalPriceParams(spot=100, volatility=0.0, time_to_expiry=1.0, risk_free_rate=0.05)) == 1.0
    assert probability_of_finishing_above(106, LognormalPriceParams(spot=100, volatility=0.0, time_to_expiry=1.0, risk_free_rate=0.05)) == 0.0

    for bad in (
        lambda: probability_of_finishing_above(-1, base),
        lambda: probability_of_finishing_above(100, LognormalPriceParams(spot=100, volatility=-0.1, time_to_expiry=1.0, risk_free_rate=0.05)),
        lambda: probability_of_finishing_between(110, 90, base),
        lambda: probability_of_finishing_between(90, math.nan, base),
    ):
        with pytest.raises(ValueError):
            bad()


def test_position_metrics_analytic_and_numerical():
    now = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp() * 1000)
    year_ms = int(MILLISECONDS_PER_YEAR)
    market = PnLMarketContext(spot=100.0, as_of_timestamp=now, risk_free_rate=0.05, dividend_yield=0.01)

    def make_leg(opt_type: str, qty: float, strike: float, iv: float, years: float = 1.0, ctx: PnLMarketContext = market) -> PnLOptionLeg:
        price = black_scholes(BlackScholesParams(
            spot=ctx.spot, strike=strike, time_to_expiry=years, volatility=iv,
            risk_free_rate=ctx.risk_free_rate, dividend_yield=ctx.dividend_yield, option_type=opt_type,  # type: ignore[arg-type]
        ))
        return PnLOptionLeg(
            option_type=opt_type,  # type: ignore[arg-type]
            quantity=qty,
            strike=strike,
            implied_volatility=iv,
            expiration_timestamp=now + int(round(years * year_ms)),
            entry_price=price,
        )

    call = make_leg("call", 1, 100, 0.2)
    be = 100 + call.entry_price
    m = calculate_position_metrics(PnLPosition(legs=[call]), market)
    assert m.method == "analytic"
    assert m.reward_to_risk_ratio is None
    assert m.break_evens[0] == pytest.approx(be, abs=1e-10)
    assert m.probability_of_profit == pytest.approx(
        probability_of_finishing_above(be, LognormalPriceParams(spot=100, volatility=0.2, time_to_expiry=1.0, risk_free_rate=0.05, dividend_yield=0.01)),
        abs=1e-12,
    )
    assert m.expected_value == pytest.approx(100 * (math.exp(0.05) - 1) * call.entry_price, abs=1e-8)
    p = m.probability_of_profit
    assert p is not None and m.average_profit is not None and m.average_loss is not None
    assert p * m.average_profit - (1 - p) * m.average_loss == pytest.approx(m.expected_value, abs=1e-8)
    assert m.kelly_fraction == pytest.approx(kelly_fraction(p, m.average_profit / m.average_loss), abs=1e-12)
    assert m.greeks.delta == pytest.approx(calculate_pnl(PnLPosition(legs=[call]), market, PnLPointOptions(include_greeks=True)).greeks.delta, abs=1e-12)
    assert calculate_position_metrics(PnLPosition(legs=[call]), market, PositionMetricsOptions(drift=0.12)).expected_value > m.expected_value + 100  # type: ignore[operator]

    # Stock-only has None horizon
    stock_m = calculate_position_metrics(PnLPosition(legs=[PnLStockLeg(quantity=100, entry_price=100)]), market)
    assert stock_m.horizon_timestamp is None and stock_m.probability_of_profit is None
    assert stock_m.max_profit == PnLBound(kind="unlimited")
    assert stock_m.max_loss == PnLBound(kind="finite", amount=10000.0)

    # Calendar forward martingale identity
    flat = PnLMarketContext(spot=100.0, as_of_timestamp=now, risk_free_rate=0.05, dividend_yield=0.0)
    years = 30.0 / 365.0
    near = make_leg("call", -1, 100, 0.25, years, flat)
    far = make_leg("call", 1, 100, 0.25, 90.0 / 365.0, flat)
    debit = 100.0 * (far.entry_price - near.entry_price)
    cal_m = calculate_position_metrics(PnLPosition(legs=[near, far]), flat)
    assert cal_m.method == "numerical"
    assert cal_m.expected_value == pytest.approx((math.exp(0.05 * years) - 1.0) * debit, abs=1e-3)
    assert cal_m.max_loss.amount == pytest.approx(debit, abs=1e-8)
    assert len(cal_m.break_evens) == 2
    assert cal_m.profit_regions == [PnLRegion(min=cal_m.break_evens[0], max=cal_m.break_evens[1])]


def test_cboe_and_reg_t_margin_requirements():
    as_of = int(dt.datetime(2021, 1, 4, tzinfo=dt.timezone.utc).timestamp() * 1000)
    opt = lambda side, qty, k, ep, exp=2: PnLOptionLeg(
        option_type=side, quantity=qty, strike=k, entry_price=ep, expiration_timestamp=_add_utc_months(as_of, exp)
    )
    stock = lambda qty, ep: PnLStockLeg(quantity=qty, entry_price=ep)

    def check(spot: float, legs: list, init_want: float, net_want: float, opts: MarginOptions | None = None):
        res = calculate_margin_requirement(
            PnLPosition(legs=legs),
            PnLMarketContext(spot=spot, as_of_timestamp=as_of, risk_free_rate=0.0),
            opts,
        )
        assert res.permitted is True
        assert res.initial_requirement == pytest.approx(init_want, abs=1e-6)
        assert res.net_requirement == pytest.approx(net_want, abs=1e-6)
        return res

    check(128.5, [opt("call", 1, 125, 5, 6)], 500, 500)
    leaps = check(78, [opt("call", 1, 80, 12, 18)], 900, 900)
    assert leaps.components == [MarginComponent(rule="longOptionMarginable", legs=[0], amount=900)]
    check(78, [opt("call", 1, 80, 12, 18)], 1200, 1200, MarginOptions(account="cash"))
    check(78, [opt("call", 1, 80, 12, 9)], 1200, 1200)

    check(95, [opt("put", -1, 80, 2)], 1000, 800)
    check(128.5, [opt("call", -1, 120, 8.4)], 3410, 2570)
    check(433.35, [opt("put", -1, 430, 7.8)], 6945.25, 6165.25, MarginOptions(broad_based_index=True))
    check(970, [opt("put", -1, 725, 3)], 14800, 14500, MarginOptions(leverage_factor=2.0))

    straddle = check(92.63, [opt("call", -1, 90, 7), opt("put", -1, 90, 3.7)], 2922.6, 1852.6)
    assert [c.rule for c in straddle.components] == ["uncoveredStraddle"]

    check(128.5, [opt("call", 1, 125, 3.8), opt("call", -1, 120, 8.4)], 880, 40)
    check(50, [opt("call", 1, 40, 15.4), opt("call", -1, 50, 7.2), opt("put", 1, 50, 1.75), opt("put", -1, 40, 0.4)], 1715, 955)
    check(92.38, [stock(100, 92.38), opt("call", -1, 90, 7)], 4619, 3919)

    csp = check(100, [opt("put", -1, 95, 2)], 9500, 9500, MarginOptions(account="cash"))
    assert csp.short_proceeds == 200 and csp.proceeds_applied == 0

    refused = calculate_margin_requirement(
        PnLPosition(legs=[opt("call", 1, 105, 1), opt("call", -1, 100, 3)]),
        PnLMarketContext(spot=100, as_of_timestamp=as_of, risk_free_rate=0.0),
        MarginOptions(account="cash"),
    )
    assert refused.permitted is False and "Uncovered calls" in (refused.reason or "")

    check(
        433.35,
        [opt("put", 1, 425, 6.4), opt("put", -1, 430, 7.8)],
        1140,
        360,
        MarginOptions(account="cash", broad_based_index=True, exercise_style="european"),
    )
