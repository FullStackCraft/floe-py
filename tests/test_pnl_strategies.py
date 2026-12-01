"""Option Screener strategies, calendars, scenarios, break-evens, and batch tests."""

from __future__ import annotations

from array import array
import datetime as dt
import math
import pytest

from floe import (
    MILLISECONDS_PER_YEAR,
    BlackScholesParams,
    PnLBatchFailure,
    PnLBatchItem,
    PnLBatchOptions,
    PnLBatchRow,
    PnLBound,
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    PnLPriceRange,
    PnLRegion,
    PnLRootSearch,
    PnLScenario,
    PnLStockLeg,
    PnLVolatilityModel,
    black_scholes,
    calculate_implied_volatility,
    calculate_pnl,
    calculate_pnl_curve,
    calculate_pnl_curves,
    prepare_pnl_position,
)
from tests.pnl_example_data import DAY, example_data

NOW = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
MARKET, STRATEGIES = example_data(NOW, 354.0)


def _pos(sid: str) -> PnLPosition:
    return next(s.position for s in STRATEGIES if s.position.id == sid)


def _k(sid: str, idx: int) -> float:
    return _pos(sid).legs[idx].strike  # type: ignore[union-attr]


def _p(sid: str, idx: int) -> float:
    return _pos(sid).legs[idx].entry_price


M = 100.0


def _expect_analytic(position: PnLPosition, break_evens: list[float], max_profit, max_loss, profit_regions=None, loss_regions=None):
    front = min(l.expiration_timestamp for l in position.legs if l.type == "option")  # type: ignore[union-attr]
    curve = calculate_pnl_curve(
        position,
        MARKET,
        PnLCurveOptions(evaluation_timestamp=front, price_range=PnLPriceRange(min=340, max=370, points=3)),
    )
    be = curve.break_evens
    assert be is not None
    assert be.method == "analytic" and be.complete and be.converged and be.ranges == []
    assert len(be.prices) == len(break_evens)
    for got, want in zip(be.prices, break_evens):
        assert got == pytest.approx(want, abs=1e-9)

    stats = curve.expiration_statistics
    assert stats is not None
    if max_profit == "unlimited":
        assert stats.max_profit == PnLBound(kind="unlimited")
    else:
        assert stats.max_profit.kind == "finite"
        assert stats.max_profit.amount == pytest.approx(max_profit, abs=1e-8)

    if max_loss == "unlimited":
        assert stats.max_loss == PnLBound(kind="unlimited")
    else:
        assert stats.max_loss.kind == "finite"
        assert stats.max_loss.amount == pytest.approx(max_loss, abs=1e-8)

    if profit_regions is not None:
        assert stats.max_profit_regions == profit_regions
    if loss_regions is not None:
        assert stats.max_loss_regions == loss_regions


def test_screener_strategies_closed_form_bounds():
    _expect_analytic(
        _pos("CC"),
        [MARKET.spot - _p("CC", 1)],
        M * (_k("CC", 1) - MARKET.spot + _p("CC", 1)),
        M * (MARKET.spot - _p("CC", 1)),
        [PnLRegion(min=_k("CC", 1), max=None)],
        [PnLRegion(min=0.0, max=0.0)],
    )
    _expect_analytic(
        _pos("CSP"),
        [_k("CSP", 0) - _p("CSP", 0)],
        M * _p("CSP", 0),
        M * (_k("CSP", 0) - _p("CSP", 0)),
        [PnLRegion(min=_k("CSP", 0), max=None)],
        [PnLRegion(min=0.0, max=0.0)],
    )
    _expect_analytic(
        _pos("LC"),
        [_k("LC", 0) + _p("LC", 0)],
        "unlimited",
        M * _p("LC", 0),
        loss_regions=[PnLRegion(min=0.0, max=_k("LC", 0))],
    )
    _expect_analytic(
        _pos("LP"),
        [_k("LP", 0) - _p("LP", 0)],
        M * (_k("LP", 0) - _p("LP", 0)),
        M * _p("LP", 0),
        [PnLRegion(min=0.0, max=0.0)],
        [PnLRegion(min=_k("LP", 0), max=None)],
    )
    credit_ic = _p("IC", 1) + _p("IC", 2) - _p("IC", 0) - _p("IC", 3)
    width_ic = max(_k("IC", 1) - _k("IC", 0), _k("IC", 3) - _k("IC", 2))
    _expect_analytic(
        _pos("IC"),
        [_k("IC", 1) - credit_ic, _k("IC", 2) + credit_ic],
        M * credit_ic,
        M * (width_ic - credit_ic),
        [PnLRegion(min=_k("IC", 1), max=_k("IC", 2))],
        [PnLRegion(min=0.0, max=_k("IC", 0)), PnLRegion(min=_k("IC", 3), max=None)],
    )
    debit_bf = _p("BF", 0) - 2 * _p("BF", 1) + _p("BF", 2)
    _expect_analytic(
        _pos("BF"),
        [_k("BF", 0) + debit_bf, _k("BF", 2) - debit_bf],
        M * (_k("BF", 1) - _k("BF", 0) - debit_bf),
        M * debit_bf,
        [PnLRegion(min=_k("BF", 1), max=_k("BF", 1))],
        [PnLRegion(min=0.0, max=_k("BF", 0)), PnLRegion(min=_k("BF", 2), max=None)],
    )


@pytest.mark.parametrize("sid", ["LCCS", "LPCS", "SCCS", "SPCS"])
def test_calendar_front_expiration_break_evens(sid: str):
    p = _pos(sid)
    front, back = p.legs[0], p.legs[1]
    assert isinstance(front, PnLOptionLeg) and isinstance(back, PnLOptionLeg)
    t = (back.expiration_timestamp - front.expiration_timestamp) / MILLISECONDS_PER_YEAR

    def oracle(spot: float) -> float:
        sign = 1.0 if front.option_type == "call" else -1.0
        front_pay = max(0.0, sign * (spot - front.strike))
        back_price = black_scholes(
            BlackScholesParams(
                spot=spot,
                strike=back.strike,
                option_type=back.option_type,
                volatility=back.implied_volatility,  # type: ignore[arg-type]
                time_to_expiry=t,
                risk_free_rate=MARKET.risk_free_rate,
                dividend_yield=MARKET.dividend_yield,
            )
        )
        return M * front.quantity * (front_pay - front.entry_price) + M * back.quantity * (back_price - back.entry_price)

    curve = calculate_pnl_curve(
        p,
        MARKET,
        PnLCurveOptions(evaluation_timestamp=front.expiration_timestamp, price_range=PnLPriceRange(min=300, max=410, points=3)),
    )
    assert curve.scenario.horizon == "frontExpiration"
    assert curve.expiration_statistics.max_profit.kind == "unavailable"
    be = curve.break_evens
    assert be is not None and be.method == "numerical" and not be.complete and be.converged
    assert len(be.prices) == 2
    for root in be.prices:
        assert abs(oracle(root)) < 1e-6
        assert math.copysign(1.0, oracle(root - 0.01)) == -math.copysign(1.0, oracle(root + 0.01))
    mid = oracle((be.prices[0] + be.prices[1]) / 2.0)
    assert (mid > 0) if sid.startswith("L") else (mid < 0)


def test_sensitivities_floating_point_rays_and_seeded_random_payoffs():
    expiry = NOW + 30 * DAY
    m = PnLMarketContext(spot=354.0, as_of_timestamp=NOW, risk_free_rate=0.04, dividend_yield=0.004)
    leg = lambda side, k, q, ep=5.0, iv=0.25: PnLOptionLeg(
        option_type=side, strike=k, quantity=q, entry_price=ep, expiration_timestamp=expiry, implied_volatility=iv
    )
    condor = PnLPosition(legs=[leg("put", 330, 1), leg("put", 340, -1), leg("call", 370, -1), leg("call", 380, 1)])

    p_fixed = calculate_pnl(condor, m, PnLPointOptions(spot=350.0, include_greeks=True))
    assert p_fixed.scenario_sensitivities.delta == pytest.approx(p_fixed.greeks.delta, abs=1e-2)
    assert p_fixed.scenario_sensitivities.gamma == pytest.approx(p_fixed.greeks.gamma, abs=1e-2)

    long_call = PnLPosition(legs=[leg("call", 355, 1)])
    p_coupled = calculate_pnl(
        long_call,
        m,
        PnLPointOptions(
            spot=354.0,
            volatility_model=PnLVolatilityModel(kind="coupled", beta_return=-0.8),
            include_greeks=True,
        ),
    )
    assert p_coupled.scenario_sensitivities.delta < p_coupled.greeks.delta - 5.0

    # Every built-in model reproduces entry premiums at reference state
    for strat in STRATEGIES:
        prep = prepare_pnl_position(strat.position, MARKET)
        for kind in ("constant", "stickyStrike", "stickyMoneyness", "coupled", "dynamic"):
            assert abs(prep.calculate_point(PnLScenario(volatility_model=PnLVolatilityModel(kind=kind))).pnl) < 1e-9  # type: ignore[arg-type]

    # Legacy IV inversion non-throwing contract
    assert calculate_implied_volatility(5, math.nan, 355, 0.04, 0, 0.1, "call") == 0.0
    assert calculate_implied_volatility(math.inf, 354, 355, 0.04, 0, 0.1, "call") == 0.0

    # Floating-point debit == spread width -> unbounded zero interval
    ray = calculate_pnl_curve(
        PnLPosition(legs=[leg("call", 100.1, 1, 0.7), leg("call", 100.8, -1, 0.0)]),
        m,
        PnLCurveOptions(evaluation_timestamp=expiry, price_range=PnLPriceRange(min=300, max=400, points=2)),
    )
    assert ray.break_evens.prices == []
    assert ray.break_evens.ranges == [PnLRegion(min=100.8, max=None)]

    # Tangent root without sign change
    t_years = 7.0 / 365.0
    sigma = 0.25
    exp7 = NOW + 7 * DAY
    peak = 355.0 * math.exp(-(m.risk_free_rate - m.dividend_yield + (sigma * sigma) / 2.0) * t_years)
    bs = lambda side: black_scholes(
        BlackScholesParams(spot=peak, strike=355.0, option_type=side, volatility=sigma, time_to_expiry=t_years, risk_free_rate=m.risk_free_rate, dividend_yield=m.dividend_yield)
    )
    tuned = PnLPosition(
        legs=[
            PnLOptionLeg(option_type="call", strike=355.0, quantity=-1, entry_price=bs("call"), expiration_timestamp=exp7, implied_volatility=sigma),
            PnLOptionLeg(option_type="put", strike=355.0, quantity=-1, entry_price=bs("put"), expiration_timestamp=exp7, implied_volatility=sigma),
        ]
    )
    t_curve = calculate_pnl_curve(tuned, m, PnLCurveOptions(price_range=PnLPriceRange(min=300, max=410, points=7)))
    assert len(t_curve.break_evens.prices) == 1
    assert t_curve.break_evens.prices[0] == pytest.approx(peak, abs=1e-3)

    prep_call = prepare_pnl_position(long_call, m)
    with pytest.raises(ValueError, match="root samples"):
        prep_call.calculate_curve(PnLCurveOptions(root_search=PnLRootSearch(samples=2)))
    with pytest.raises(ValueError, match="tolerance"):
        prep_call.calculate_curve(PnLCurveOptions(root_search=PnLRootSearch(spot_tolerance=0.0)))


def test_batch_curves_memoryview_and_error_modes():
    positions = [s.position for s in STRATEGIES]
    pr = PnLPriceRange(min=300, max=410, points=40)
    items = [PnLBatchItem(position=pos, market=MARKET) for pos in positions]
    batch = calculate_pnl_curves(items, PnLBatchOptions(price_range=pr, include_break_evens=False, include_statistics=False))

    assert len(batch.grids) == 1
    assert batch.points_per_curve == 40
    assert batch.position_ids == [p.id for p in positions]
    assert len(batch.pnl) == 40 * len(positions)
    assert isinstance(batch.pnl, array)
    # Zero-copy PEP 3118 memoryview slice check
    mv = memoryview(batch.pnl)
    assert list(mv[0:40]) == list(batch.pnl[0:40])

    for i, pos in enumerate(positions):
        row = batch.rows[i]
        assert isinstance(row, PnLBatchRow)
        assert row.offset == 40 * i and row.length == 40 and row.grid_index == 0
        single = calculate_pnl_curve(pos, MARKET, PnLCurveOptions(spots=batch.grids[0], include_break_evens=False))
        grid_set = set(batch.grids[0])
        assert list(batch.pnl[i * 40 : (i + 1) * 40]) == [p.pnl for p in single.points if p.spot in grid_set]

    late = PnLCurveOptions(evaluation_timestamp=NOW + 20 * DAY)
    err_items = [
        PnLBatchItem(position=positions[14], market=MARKET, options=late),
        PnLBatchItem(position=positions[2], market=MARKET, options=late),
        PnLBatchItem(position=PnLPosition(legs=[]), market=MARKET, options=PnLCurveOptions(price_range=pr)),
        PnLBatchItem(position=PnLPosition(legs=[]), market=MARKET),
    ]
    with pytest.raises(ValueError, match=r"^Batch row 1: Evaluation after earliest expiration"):
        calculate_pnl_curves(err_items, PnLBatchOptions(price_range=pr))

    collected = calculate_pnl_curves(err_items, PnLBatchOptions(on_error="collect"))
    ok, after, invalid, unknown = collected.rows
    assert isinstance(ok, PnLBatchRow) and ok.error is None
    assert isinstance(after, PnLBatchFailure) and after.position_id == "LC" and after.error.startswith("Batch row 1: Evaluation after")
    assert all(math.isnan(x) for x in collected.pnl[after.offset : after.offset + after.length])
    assert isinstance(invalid, PnLBatchFailure) and invalid.length == 40 and "requires legs" in invalid.error
    assert isinstance(unknown, PnLBatchFailure) and unknown.grid_index == -1 and unknown.length == 0
    assert collected.points_per_curve is None
