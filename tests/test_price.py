"""Tests for terminal underlying price curves (lognormal, gaussian, and implied)."""

from __future__ import annotations

from dataclasses import replace
import math
import pytest

from floe import (
    BlackScholesParams,
    NormalizedOption,
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLPriceRange,
    PriceCurveOptions,
    PriceModel,
    PricePoint,
    PriceRange,
    black_scholes,
    calculate_pnl_curve,
    calculate_price_curve,
)

MARKET = PnLMarketContext(spot=100.0, as_of_timestamp=0, risk_free_rate=0.04)
EVAL_TS = 365 * 86_400_000


def _call(strike: float) -> NormalizedOption:
    bid = black_scholes(
        BlackScholesParams(
            spot=100.0,
            strike=strike,
            option_type="call",
            time_to_expiry=1.0,
            volatility=0.2,
            risk_free_rate=0.04,
        )
    )
    return NormalizedOption(
        strike=strike,
        bid=bid,
        ask=bid,
        expiration_timestamp=EVAL_TS,
        option_type="call",
        underlying="TEST",
    )


def _implied(call_options: list[NormalizedOption], spots: list[float] | None = None):
    return calculate_price_curve(
        MARKET,
        PriceCurveOptions(
            evaluation_timestamp=EVAL_TS,
            model=PriceModel(kind="implied", call_options=call_options),
            spots=spots,
        ),
    )


def test_one_year_analytical_fixtures_and_equal_tails():
    g = calculate_price_curve(
        MARKET,
        PriceCurveOptions(
            evaluation_timestamp=EVAL_TS,
            volatility=0.2,
            model=PriceModel(kind="gaussian", drift=0.05),
            spots=[85.0, 105.0, 125.0],
        ),
    )
    assert g.mean == 105.0
    assert g.standard_deviation == 20.0
    assert g.points[1].density == pytest.approx(0.019947114, abs=1e-8)
    assert g.points[0].cdf == pytest.approx(0.158655254, abs=1e-8)
    assert g.covered_probability == pytest.approx(0.682689492, abs=1e-8)

    l = calculate_price_curve(
        MARKET,
        PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=0.2, spots=[0.0, 100.0]),
    )
    assert l.model == "lognormal"
    assert l.points[0] == PricePoint(spot=0.0, density=0.0, cdf=0.0)
    assert l.mean == 100.0
    assert l.median == pytest.approx(98.01986733, abs=1e-7)
    assert l.standard_deviation == pytest.approx(20.20167671, abs=1e-7)
    assert l.points[1].density == pytest.approx(0.019847627, abs=1e-8)
    assert l.points[1].cdf == pytest.approx(0.539827837, abs=1e-8)
    assert l.expected_moves.one_sigma.lower == pytest.approx(80.25188, abs=1e-4)
    assert l.expected_moves.one_sigma.upper == pytest.approx(119.72174, abs=1e-4)

    default = calculate_price_curve(MARKET, PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=0.2))
    assert len(default.points) == 500
    assert default.expected_moves == l.expected_moves


@pytest.mark.parametrize("kind", ["gaussian", "lognormal"])
def test_integration_and_ranges(kind):
    d = calculate_price_curve(
        MARKET,
        PriceCurveOptions(
            evaluation_timestamp=EVAL_TS,
            volatility=0.2,
            model=PriceModel(kind=kind),
            price_range=PriceRange(min=0.0, max=400.0, points=4001),
        ),
    )
    area = 0.0
    for prev, curr in zip(d.points, d.points[1:]):
        area += (curr.density + prev.density) * 0.05
        assert curr.cdf >= prev.cdf
    assert area == pytest.approx(1.0, abs=1e-5)

    for iv in (d.expected_moves.one_sigma, d.expected_moves.two_sigma, d.expected_moves.three_sigma):
        sub = calculate_price_curve(
            MARKET,
            PriceCurveOptions(
                evaluation_timestamp=EVAL_TS,
                volatility=0.2,
                model=PriceModel(kind=kind),
                spots=[iv.lower, iv.upper],
            ),
        )
        assert sub.covered_probability == pytest.approx(iv.probability, abs=1e-10)


@pytest.mark.parametrize("irregular", [True, False])
def test_implied_recovers_black_scholes(irregular: bool):
    calls = [_call(20.0 + i / 8.0 + (0.04 if irregular and i % 2 else 0.0)) for i in range(1841)]
    d = _implied(calls, [0.0, 100.0, 250.0])
    assert d.model == "implied"
    assert d.diagnostics is not None
    assert d.diagnostics.raw_mass == pytest.approx(1.0, abs=1e-4)
    assert d.mean == pytest.approx(104.08108, abs=1e-2)
    assert d.standard_deviation == pytest.approx(21.026, abs=1e-1)
    assert d.points[1].cdf == pytest.approx(0.460172, abs=1e-4)
    assert d.points[1].density == pytest.approx(0.0198476, abs=1e-5)
    assert d.covered_probability == 1.0

    for iv in (d.expected_moves.one_sigma, d.expected_moves.two_sigma, d.expected_moves.three_sigma):
        assert _implied(calls, [iv.lower, iv.upper]).covered_probability == pytest.approx(iv.probability, abs=1e-10)


def test_triangular_density_clipped_noise_and_invalid_quotes():
    a = [_call(s) for s in (90.0, 100.0, 110.0)]
    d = _implied(a, [90.0, 95.0, 100.0, 110.0])
    assert d.points[1].cdf == pytest.approx(0.125)
    assert d.standard_deviation == pytest.approx(math.sqrt(100.0 / 6.0))

    noisy_calls = [
        replace(_call(s), bid=m, ask=m)
        for s, m in zip((90.0, 100.0, 110.0, 120.0), (12.0, 8.0, 1.0, 0.1))
    ]
    noisy = _implied(noisy_calls)
    assert noisy.diagnostics is not None and noisy.diagnostics.clipped_strikes == 1

    invalid_lists = [
        a[1:],
        [*a, a[0]],
        [replace(c, bid=1.0, ask=1.0) for c in a],
        [replace(a[0], expiration_timestamp=2), *a[1:]],
        [replace(a[0], bid=-1.0), *a[1:]],
        [replace(a[0], ask=0.0), *a[1:]],
        [replace(a[0], option_type="put"), *a[1:]],
    ]
    for inv in invalid_lists:
        with pytest.raises(ValueError):
            _implied(inv)


def test_uses_exact_pnl_coordinates():
    pnl_res = calculate_pnl_curve(
        PnLPosition(
            legs=[
                PnLOptionLeg(
                    option_type="call",
                    strike=101.0,
                    expiration_timestamp=EVAL_TS,
                    quantity=1,
                    entry_price=3.0,
                    implied_volatility=0.2,
                )
            ]
        ),
        MARKET,
        PnLCurveOptions(evaluation_timestamp=EVAL_TS, price_range=PnLPriceRange(min=50.0, max=150.0, points=10)),
    )
    spots = [p.spot for p in pnl_res.points]
    assert 101.0 in spots
    res = calculate_price_curve(MARKET, PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=0.2, spots=spots))
    assert [p.spot for p in res.points] == spots


def test_rejects_degenerate_inputs():
    bad_options = [
        PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=0.0),
        PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=-1.0),
        PriceCurveOptions(evaluation_timestamp=0, volatility=0.2),
        PriceCurveOptions(evaluation_timestamp=-1, volatility=0.2),
        PriceCurveOptions(evaluation_timestamp=EVAL_TS, volatility=0.2, spots=[2.0, 1.0]),
        PriceCurveOptions(
            evaluation_timestamp=EVAL_TS,
            volatility=0.2,
            spots=[1.0],
            price_range=PriceRange(min=0.0, max=1.0, points=2),
        ),
    ]
    for bad in bad_options:
        with pytest.raises(ValueError):
            calculate_price_curve(MARKET, bad)
