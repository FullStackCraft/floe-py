"""Core unit tests for floe.pnl and unrounded Black-Scholes parity."""

from __future__ import annotations

import datetime as dt
import math
import pytest

from floe import (
    MILLISECONDS_PER_YEAR,
    BlackScholesParams,
    IVSurface,
    PnLBatchItem,
    PnLBatchOptions,
    PnLBound,
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    PnLPriceRange,
    PnLRegion,
    PnLScenario,
    PnLScenarioAxis,
    PnLStockLeg,
    PnLSurfaceOptions,
    PnLVolatilityModel,
    black_scholes,
    calculate_greeks,
    calculate_implied_volatility,
    calculate_pnl,
    calculate_pnl_curve,
    calculate_pnl_curves,
    calculate_pnl_surface,
    prepare_pnl_position,
)
from floe.pnl.breakeven import numerical_roots
from tests.pnl_example_data import example_data

YEAR = int(MILLISECONDS_PER_YEAR)
NOW = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp() * 1000)
EXPIRY = NOW + YEAR
MARKET = PnLMarketContext(spot=100.0, as_of_timestamp=NOW, risk_free_rate=0.0)


def _opt(side: str = "call", quantity: float = 1.0, strike: float = 100.0, entry_price: float = 5.0, iv: float | None = 0.2, mult: float | None = None) -> PnLOptionLeg:
    return PnLOptionLeg(
        option_type=side,  # type: ignore[arg-type]
        quantity=quantity,
        strike=strike,
        entry_price=entry_price,
        expiration_timestamp=EXPIRY,
        implied_volatility=iv,
        multiplier=mult,
    )


def _stock(quantity: float) -> PnLStockLeg:
    return PnLStockLeg(quantity=quantity, entry_price=100.0)


def _pos(*legs) -> PnLPosition:
    return PnLPosition(id="trade", legs=list(legs))


def _stats(*legs):
    return calculate_pnl_curve(
        _pos(*legs),
        MARKET,
        PnLCurveOptions(evaluation_timestamp=EXPIRY, price_range=PnLPriceRange(min=80, max=120, points=3)),
    )


def test_unrounded_bsm_parity_and_validation():
    b = dict(spot=100.0, strike=100.0, volatility=0.2, time_to_expiry=1.0, risk_free_rate=0.05, option_type="call")
    assert black_scholes(BlackScholesParams(**b)) == pytest.approx(10.450583572185565, abs=1e-11)
    call = black_scholes(BlackScholesParams(**b, dividend_yield=0.02))
    put = black_scholes(BlackScholesParams(**{**b, "option_type": "put"}, dividend_yield=0.02))
    assert call - put == pytest.approx(100.0 * (math.exp(-0.02) - math.exp(-0.05)), abs=1e-12)
    assert black_scholes(BlackScholesParams(**{**b, "volatility": 0.0})) == pytest.approx(100.0 * (1.0 - math.exp(-0.05)), abs=1e-12)
    assert black_scholes(BlackScholesParams(**{**b, "spot": 0.0, "option_type": "put"})) == 100.0 * math.exp(-0.05)
    assert black_scholes(BlackScholesParams(**{**b, "spot": 110.0, "time_to_expiry": 1e-14})) == pytest.approx(10.0, abs=1e-10)
    assert black_scholes(BlackScholesParams(**{**b, "spot": 1e-200})) == 0.0
    assert black_scholes(BlackScholesParams(**{**b, "spot": 1e200})) == 1e200
    assert calculate_greeks(BlackScholesParams(**b)).price == 10.45
    assert calculate_implied_volatility(black_scholes(BlackScholesParams(**b)), 100, 100, 0.05, 0, 1, "call") == pytest.approx(20.0, abs=1e-5)

    for invalid in (
        {"spot": -1.0},
        {"volatility": -1.0},
        {"time_to_expiry": -1.0},
        {"strike": math.nan},
        {"risk_free_rate": math.inf},
    ):
        with pytest.raises(ValueError):
            black_scholes(BlackScholesParams(**{**b, **invalid}))


@pytest.mark.parametrize(
    ("leg", "spot", "profit"),
    [
        (_opt("call"), 105.0, 0.0),
        (_opt("call", -1), 115.0, -1000.0),
        (_opt("put"), 0.0, 9500.0),
        (_opt("put", -1), 0.0, -9500.0),
        (_stock(-3), 80.0, 60.0),
        (_opt("call", mult=10.0), 120.0, 150.0),
    ],
)
def test_signed_intrinsic_and_fee_accounting(leg, spot, profit):
    def explode(_ctx):
        raise RuntimeError("expired leg requested IV")

    p = calculate_pnl(
        PnLPosition(legs=[leg], fees=2.0),
        MARKET,
        PnLPointOptions(
            spot=spot,
            evaluation_timestamp=EXPIRY,
            include_leg_breakdown=True,
            volatility_resolver=explode,
        ),
    )
    assert p.pnl == profit - 2.0
    assert p.legs is not None and p.legs[0].pnl == profit
    assert p.position_value - p.total_entry_cost - 2.0 == p.pnl


def test_global_bounds_exact_roots_and_regions():
    assert _stats(_opt("call", -1)).expiration_statistics.max_loss == PnLBound(kind="unlimited")
    covered = _stats(_stock(100), _opt("call", -1))
    assert covered.expiration_statistics.max_profit == PnLBound(kind="finite", amount=500.0)
    assert covered.expiration_statistics.max_loss == PnLBound(kind="finite", amount=9500.0)
    assert covered.expiration_statistics.max_profit_regions == [PnLRegion(min=100.0, max=None)]
    assert covered.expiration_statistics.max_loss_regions == [PnLRegion(min=0.0, max=0.0)]

    assert _stats(_opt("call")).expiration_statistics.max_profit.kind == "unlimited"
    assert _stats(_opt("put"), _stock(100)).expiration_statistics.max_loss == PnLBound(kind="finite", amount=500.0)
    assert _stats(_opt("call"), _opt("put")).break_evens.prices == [90.0, 110.0]
    assert _stats(_opt("call", 1, 150, 20)).break_evens.prices == [170.0]
    assert _stats(_opt("call", 1, 100, 0)).break_evens.ranges == [PnLRegion(min=0.0, max=100.0)]
    assert _stats(_opt("put", 1, 100, 0)).break_evens.ranges == [PnLRegion(min=100.0, max=None)]
    flat = _stats(_opt("call"), _opt("call", -1)).break_evens
    assert flat.prices == []
    assert flat.ranges == [PnLRegion(min=0.0, max=None)]


def test_independent_strategy_payoff_oracle():
    m, strategies = example_data(NOW, 354.0)
    for strat in strategies:
        p = strat.position
        prep = prepare_pnl_position(p, m)
        front = prep.earliest_expiration
        assert front is not None
        curve = prep.calculate_curve(PnLCurveOptions(evaluation_timestamp=front, price_range=PnLPriceRange(min=300, max=400, points=13)))
        for pt in curve.points:
            expected = 0.0
            for l in p.legs:
                if l.type == "stock":
                    expected += l.quantity * (pt.spot - l.entry_price)
                else:
                    price = (
                        max(0.0, (-1.0 if l.option_type == "put" else 1.0) * (pt.spot - l.strike))
                        if l.expiration_timestamp == front
                        else black_scholes(
                            BlackScholesParams(
                                spot=pt.spot,
                                strike=l.strike,
                                option_type=l.option_type,
                                volatility=l.implied_volatility,  # type: ignore[arg-type]
                                time_to_expiry=(l.expiration_timestamp - front) / MILLISECONDS_PER_YEAR,
                                risk_free_rate=m.risk_free_rate,
                                dividend_yield=m.dividend_yield,
                            )
                        )
                    )
                    expected += l.quantity * 100.0 * (price - l.entry_price)
            assert pt.pnl == pytest.approx(expected, abs=1e-9)
        has_later = any(l.type == "option" and l.expiration_timestamp > front for l in p.legs)
        assert (curve.expiration_statistics.max_loss.kind == "unavailable") == has_later


def test_volatility_models_tenor_interpolation_and_custom_stress():
    leg = _opt("call", iv=None)
    surface = IVSurface(put_call="call", expiration_date=EXPIRY, strikes=[80.0, 100.0, 120.0], smoothed_ivs=[40.0, 30.0, 20.0])
    prep = prepare_pnl_position(_pos(leg), PnLMarketContext(spot=100.0, as_of_timestamp=NOW, risk_free_rate=0.0, iv_surfaces=[surface]))
    surface.smoothed_ivs[1] = 99.0

    def iv(**kwargs) -> float:
        return prep.calculate_point(PnLPointOptions(include_leg_breakdown=True, **kwargs)).legs[0].implied_volatility  # type: ignore[index,return-value]

    assert iv(spot=125.0) == 0.3
    assert iv(spot=125.0, volatility_model=PnLVolatilityModel(kind="stickyStrike"), volatility_shift=-0.05) == 0.25
    assert iv(spot=125.0, volatility_model=PnLVolatilityModel(kind="stickyMoneyness")) == 0.4
    ret = math.log(1.25)
    model = PnLVolatilityModel(kind="dynamic", beta_return=-0.2, beta_abs_return=0.1, skew=0.3, curvature=2.0)
    dyn = iv(spot=125.0, volatility_model=model, volatility_shift=0.05)
    assert dyn == pytest.approx(0.45 - 0.4 * ret + 2.0 * ret * ret, abs=1e-12)
    assert prep.resolve_smile(0, [100.0], PnLScenario(spot=125.0, volatility_model=model, volatility_shift=0.05)).implied_volatilities[0] == dyn
    assert iv(spot=125.0, volatility_model=PnLVolatilityModel(kind="coupled", beta_return=-0.5)) == pytest.approx(0.3 - 0.5 * ret)
    assert iv(volatility_shift=-1.0) == 0.0
    assert iv(volatility_model=model, volatility_resolver=lambda _c: 0.4, volatility_shift=0.1) == 0.5

    missing = prepare_pnl_position(_pos(leg), MARKET)
    with pytest.raises(ValueError, match="Missing IV"):
        missing.calculate_point()
    assert missing.calculate_point(PnLPointOptions(volatility_resolver=lambda ctx: ctx.base_iv or 0.2)).pnl == pytest.approx(296.55674554, abs=1e-7)

    interp = prepare_pnl_position(
        _pos(leg),
        PnLMarketContext(
            spot=100.0,
            as_of_timestamp=NOW,
            risk_free_rate=0.0,
            iv_surfaces=[
                IVSurface(put_call="call", expiration_date=NOW + YEAR // 2, strikes=[80.0, 100.0, 120.0], smoothed_ivs=[20.0, 20.0, 20.0]),
                IVSurface(put_call="call", expiration_date=NOW + int(1.5 * YEAR), strikes=[80.0, 100.0, 120.0], smoothed_ivs=[40.0, 40.0, 40.0]),
            ],
        ),
    )
    assert interp.calculate_point(PnLPointOptions(include_leg_breakdown=True)).legs[0].implied_volatility == pytest.approx(math.sqrt(0.13))


def test_adaptive_roots_batches_envelopes_and_surfaces():
    r = numerical_roots(lambda x: (x - 2.345) ** 2 * (x - 6.789), 0.0, 10.0, [])
    assert len(r.prices) == 2
    assert r.prices[0] == pytest.approx(2.345, abs=1e-6)
    assert r.prices[1] == pytest.approx(6.789, abs=1e-6)
    assert numerical_roots(lambda x: -1.0 if x < 1.234 else 1.0, 0.0, 2.0, []).converged is False

    p = _pos(_opt("call", -1), _opt("put", 2, 90))
    prep = prepare_pnl_position(p, MARKET)
    spots = [85.0, 100.0, 115.0]
    shifts = [-0.15, 0.0, 0.3]

    batch = calculate_pnl_curves(
        [
            PnLBatchItem(prepared=prep),
            PnLBatchItem(position=p, market=MARKET),
            PnLBatchItem(
                position=PnLPosition(id="other", symbol="ABC", legs=p.legs),
                market=PnLMarketContext(spot=14.0, as_of_timestamp=NOW, risk_free_rate=0.0),
                options=PnLCurveOptions(spots=[1.0, 15.0]),
            ),
        ],
        PnLBatchOptions(spots=spots, include_break_evens=False, include_statistics=False),
    )
    assert len(batch.grids) == 2
    assert [row.offset for row in batch.rows] == [0, 3, 6]
    assert batch.rows[2].scenario.symbol == "ABC"  # type: ignore[union-attr]
    assert batch.rows[0].break_evens is None  # type: ignore[union-attr]
    assert batch.rows[0].points is None  # type: ignore[union-attr]

    env = prep.calculate_envelope(PnLCurveOptions(spots=spots), [PnLScenario(volatility_shift=s) for s in shifts])
    for i, spot in enumerate(spots):
        pnls = [calculate_pnl(p, MARKET, PnLScenario(spot=spot, volatility_shift=s)).pnl for s in shifts]
        assert env.min_pnl[i] == min(pnls)
        assert env.max_pnl[i] == max(pnls)
        assert batch.pnl[i] == pnls[1]
        assert batch.pnl[3 + i] == pnls[1]

    axes = {"spot": spots, "time": [float(NOW), float(EXPIRY)], "volatilityShift": shifts}
    for xd, yd in (
        ("time", "spot"),
        ("spot", "time"),
        ("volatilityShift", "spot"),
        ("spot", "volatilityShift"),
        ("time", "volatilityShift"),
        ("volatilityShift", "time"),
    ):
        surf = calculate_pnl_surface(
            p,
            MARKET,
            PnLSurfaceOptions(
                x=PnLScenarioAxis(dimension=xd, values=axes[xd]),  # type: ignore[arg-type]
                y=PnLScenarioAxis(dimension=yd, values=axes[yd]),  # type: ignore[arg-type]
            ),
        )
        idx = 0
        for yv in axes[yd]:
            for xv in axes[xd]:
                kw = {}
                for dim, val in ((xd, xv), (yd, yv)):
                    if dim == "spot":
                        kw["spot"] = val
                    elif dim == "time":
                        kw["evaluation_timestamp"] = int(val)
                    else:
                        kw["volatility_shift"] = val
                assert surf.pnl[idx] == prep.calculate_point(PnLScenario(**kw)).pnl
                idx += 1
