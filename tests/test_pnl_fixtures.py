"""Cross-language mathematical consistency tests against canonical JSON fixtures."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from floe import (
    IVSurface,
    PnLCurveOptions,
    PnLLeg,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    PnLRegion,
    PnLScenarioAxis,
    PnLStockLeg,
    PnLSurfaceOptions,
    PnLVolatilityModel,
    calculate_pnl,
    calculate_pnl_surface,
    prepare_pnl_position,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "pnl_fixtures.json"


def _load_market(raw: dict) -> PnLMarketContext:
    return PnLMarketContext(
        spot=raw["spot"],
        as_of_timestamp=raw["asOfTimestamp"],
        risk_free_rate=raw["riskFreeRate"],
        dividend_yield=raw.get("dividendYield", 0.0),
        iv_surfaces=[
            IVSurface(
                put_call=s["putCall"],
                expiration_date=s["expirationDate"],
                strikes=s["strikes"],
                raw_ivs=s["rawIVs"],
                smoothed_ivs=s["smoothedIVs"],
            )
            for s in raw.get("ivSurfaces", [])
        ],
    )


def _load_leg(raw: dict) -> PnLLeg:
    if raw["type"] == "stock":
        return PnLStockLeg(quantity=raw["quantity"], entry_price=raw["entryPrice"], id=raw.get("id"))
    return PnLOptionLeg(
        option_type=raw["optionType"],
        strike=raw["strike"],
        expiration_timestamp=raw["expirationTimestamp"],
        quantity=raw["quantity"],
        entry_price=raw["entryPrice"],
        implied_volatility=raw.get("impliedVolatility"),
        multiplier=raw.get("multiplier"),
        id=raw.get("id"),
    )


def _load_position(raw: dict) -> PnLPosition:
    return PnLPosition(
        id=raw.get("id"),
        symbol=raw.get("symbol"),
        fees=raw.get("fees"),
        legs=[_load_leg(l) for l in raw["legs"]],
    )


def _load_vol_model(raw: dict | None) -> PnLVolatilityModel | None:
    if raw is None:
        return None
    return PnLVolatilityModel(
        kind=raw["kind"],
        beta_return=raw.get("betaReturn"),
        beta_abs_return=raw.get("betaAbsReturn"),
        skew=raw.get("skew"),
        curvature=raw.get("curvature"),
        annual_drift=raw.get("annualDrift"),
    )


def _load_regions(raw: list[dict]) -> list[PnLRegion]:
    return [PnLRegion(min=r["min"], max=r["max"]) for r in raw]


def test_cross_language_json_fixtures():
    fx = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    tol = fx["tolerances"]
    market = _load_market(fx["market"])

    for sf in fx["strategyFixtures"]:
        pos = _load_position(sf["position"])
        prep = prepare_pnl_position(pos, market)
        assert prep.earliest_expiration == sf["earliestExpiration"]
        assert prep.total_entry_cost == pytest.approx(sf["totalEntryCost"], abs=tol["pnl"])

        # Horizon curve
        h_opts = sf["horizonCurve"]["options"]
        hc = prep.calculate_curve(
            PnLCurveOptions(
                evaluation_timestamp=h_opts["evaluationTimestamp"],
                spots=h_opts["spots"],
            )
        )
        assert hc.pnl_at_current_spot == pytest.approx(sf["horizonCurve"]["pnlAtCurrentSpot"], abs=tol["pnl"])
        assert len(hc.points) == len(sf["horizonCurve"]["points"])
        for got, want in zip(hc.points, sf["horizonCurve"]["points"]):
            assert got.spot == pytest.approx(want["spot"], abs=tol["breakEven"])
            assert got.position_value == pytest.approx(want["positionValue"], abs=tol["pnl"])
            assert got.pnl == pytest.approx(want["pnl"], abs=tol["pnl"])

        assert len(hc.break_evens.prices) == len(sf["horizonCurve"]["breakEvens"]["prices"])
        for got, want in zip(hc.break_evens.prices, sf["horizonCurve"]["breakEvens"]["prices"]):
            assert got == pytest.approx(want, abs=tol["breakEven"])

        exp_stats = sf["horizonCurve"]["expirationStatistics"]
        assert hc.expiration_statistics.max_profit.kind == exp_stats["maxProfit"]["kind"]
        if exp_stats["maxProfit"]["kind"] == "finite":
            assert hc.expiration_statistics.max_profit.amount == pytest.approx(exp_stats["maxProfit"]["amount"], abs=tol["pnl"])
        if exp_stats["maxLoss"]["kind"] == "finite":
            assert hc.expiration_statistics.max_loss.amount == pytest.approx(exp_stats["maxLoss"]["amount"], abs=tol["pnl"])
        assert hc.expiration_statistics.max_profit_regions == _load_regions(exp_stats["maxProfitRegions"])
        assert hc.expiration_statistics.max_loss_regions == _load_regions(exp_stats["maxLossRegions"])

        # Theoretical curve
        t_opts = sf["theoreticalCurve"]["options"]
        tc = prep.calculate_curve(
            PnLCurveOptions(
                evaluation_timestamp=t_opts["evaluationTimestamp"],
                volatility_shift=t_opts["volatilityShift"],
                spots=t_opts["spots"],
            )
        )
        assert tc.pnl_at_current_spot == pytest.approx(sf["theoreticalCurve"]["pnlAtCurrentSpot"], abs=tol["pnl"])
        assert len(tc.points) == len(sf["theoreticalCurve"]["points"])
        for got, want in zip(tc.points, sf["theoreticalCurve"]["points"]):
            assert got.spot == pytest.approx(want["spot"], abs=tol["breakEven"])
            assert got.pnl == pytest.approx(want["pnl"], abs=tol["pnl"])
        for got, want in zip(tc.break_evens.prices, sf["theoreticalCurve"]["breakEvens"]["prices"]):
            assert got == pytest.approx(want, abs=tol["breakEven"])

    for pf in fx["pointScenarioFixtures"]:
        pos = _load_position(pf["position"])
        sc = pf["scenario"]
        res = calculate_pnl(
            pos,
            market,
            PnLPointOptions(
                spot=sc["spot"],
                evaluation_timestamp=sc["evaluationTimestamp"],
                volatility_shift=sc["volatilityShift"],
                volatility_model=_load_vol_model(sc["volatilityModel"]),
                include_leg_breakdown=sc["includeLegBreakdown"],
                include_greeks=sc["includeGreeks"],
                include_expiration_curve=sc["includeExpirationCurve"],
            ),
        )
        want = pf["expected"]
        assert res.pnl == pytest.approx(want["pnl"], abs=tol["pnl"])
        assert res.position_value == pytest.approx(want["positionValue"], abs=tol["pnl"])
        assert res.expiration_pnl == pytest.approx(want["expirationPnL"], abs=tol["pnl"])
        for got_leg, want_leg in zip(res.legs, want["legs"]):  # type: ignore[arg-type]
            assert got_leg.theoretical_price == pytest.approx(want_leg["theoreticalPrice"], abs=tol["price"])
            assert got_leg.implied_volatility == pytest.approx(want_leg["impliedVolatility"], abs=tol["price"])
        assert res.greeks.delta == pytest.approx(want["greeks"]["delta"], abs=tol["greeks"])
        assert res.greeks.gamma == pytest.approx(want["greeks"]["gamma"], abs=tol["greeks"])
        assert res.greeks.theta == pytest.approx(want["greeks"]["theta"], abs=tol["greeks"])
        assert res.greeks.vega == pytest.approx(want["greeks"]["vega"], abs=tol["greeks"])
        assert res.greeks.rho == pytest.approx(want["greeks"]["rho"], abs=tol["greeks"])
        assert res.scenario_sensitivities.delta == pytest.approx(want["scenarioSensitivities"]["delta"], abs=tol["sensitivities"])
        assert res.scenario_sensitivities.gamma == pytest.approx(want["scenarioSensitivities"]["gamma"], abs=tol["sensitivities"])

    for surf_fx in fx["surfaceFixtures"]:
        pos = _load_position(surf_fx["position"])
        opts = surf_fx["options"]
        res = calculate_pnl_surface(
            pos,
            market,
            PnLSurfaceOptions(
                x=PnLScenarioAxis(dimension=opts["x"]["dimension"], values=opts["x"]["values"]),
                y=PnLScenarioAxis(dimension=opts["y"]["dimension"], values=opts["y"]["values"]),
                evaluation_timestamp=opts.get("evaluationTimestamp"),
                volatility_shift=opts.get("volatilityShift"),
                volatility_model=_load_vol_model(opts.get("volatilityModel")),
            ),
        )
        want_s = surf_fx["expected"]
        assert res.width == want_s["width"] and res.height == want_s["height"]
        assert res.min_pnl == pytest.approx(want_s["minPnL"], abs=tol["pnl"])
        assert res.max_pnl == pytest.approx(want_s["maxPnL"], abs=tol["pnl"])
        for got_v, want_v in zip(res.pnl, want_s["pnl"]):
            assert got_v == pytest.approx(want_v, abs=tol["pnl"])
