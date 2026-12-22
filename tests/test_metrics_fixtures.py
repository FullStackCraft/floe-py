"""Cross-language mathematical & margin consistency tests against canonical JSON fixtures."""

from __future__ import annotations

import json
import math
from pathlib import Path
import pytest

from floe import (
    AnnualizedReturnOptions,
    IVSurface,
    LognormalPriceParams,
    MarginOptions,
    PnLLeg,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLStockLeg,
    PositionMetricsOptions,
    annualized_return,
    calculate_margin_requirement,
    calculate_position_metrics,
    kelly_fraction,
    probability_of_finishing_above,
    probability_of_finishing_below,
    probability_of_finishing_between,
    reward_to_risk_ratio,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "metrics_fixtures.json"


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


def _load_lognormal_params(raw: dict) -> LognormalPriceParams:
    return LognormalPriceParams(
        spot=raw["spot"],
        volatility=raw["volatility"],
        time_to_expiry=raw["timeToExpiry"],
        risk_free_rate=raw["riskFreeRate"],
        dividend_yield=raw.get("dividendYield", 0.0),
        drift=raw.get("drift"),
    )


def _assert_opt_close(got: float | None, want: float | None, tol: float, label: str) -> None:
    if want is None:
        assert got is None, f"{label}: got {got}, want None"
    else:
        assert got is not None, f"{label}: got None, want {want}"
        assert got == pytest.approx(want, abs=tol), f"{label}: got {got}, want {want}"


def _assert_margin_equal(got, want: dict, tol: float, label: str) -> None:
    assert got.permitted == want["permitted"], f"{label}.permitted mismatch"
    _assert_opt_close(got.initial_requirement, want["initialRequirement"], tol, f"{label}.initialRequirement")
    assert got.short_proceeds == pytest.approx(want["shortProceeds"], abs=tol), f"{label}.shortProceeds"
    assert got.proceeds_applied == pytest.approx(want["proceedsApplied"], abs=tol), f"{label}.proceedsApplied"
    _assert_opt_close(got.net_requirement, want["netRequirement"], tol, f"{label}.netRequirement")
    assert len(got.components) == len(want["components"]), f"{label}.components length mismatch"
    for gc, wc in zip(got.components, want["components"]):
        assert gc.rule == wc["rule"], f"{label}.component.rule mismatch"
        assert gc.amount == pytest.approx(wc["amount"], abs=tol), f"{label}.component.amount mismatch"


def _assert_metrics_equal(got, want: dict, tol: dict, label: str) -> None:
    assert got.total_entry_cost == pytest.approx(want["totalEntryCost"], abs=tol["money"]), f"{label}.totalEntryCost"
    assert got.horizon_timestamp == want["horizonTimestamp"], f"{label}.horizonTimestamp"
    _assert_opt_close(got.days_to_expiration, want["daysToExpiration"], 1e-6, f"{label}.daysToExpiration")
    assert got.method == want["method"], f"{label}.method"
    assert got.max_profit.kind == want["maxProfit"]["kind"], f"{label}.maxProfit.kind"
    if got.max_profit.kind == "finite":
        assert got.max_profit.amount == pytest.approx(want["maxProfit"]["amount"], abs=tol["pnlBound"])
    assert got.max_loss.kind == want["maxLoss"]["kind"], f"{label}.maxLoss.kind"
    if got.max_loss.kind == "finite":
        assert got.max_loss.amount == pytest.approx(want["maxLoss"]["amount"], abs=tol["pnlBound"])
    assert len(got.break_evens) == len(want["breakEvens"]), f"{label}.breakEvens len"
    for gb, wb in zip(got.break_evens, want["breakEvens"]):
        assert gb == pytest.approx(wb, abs=tol["breakEven"]), f"{label}.breakEven"
    _assert_opt_close(got.volatility, want["volatility"], tol["probability"], f"{label}.volatility")
    assert got.drift == pytest.approx(want["drift"], abs=tol["probability"]), f"{label}.drift"
    _assert_opt_close(got.probability_of_profit, want["probabilityOfProfit"], tol["probability"], f"{label}.pop")
    _assert_opt_close(got.expected_value, want["expectedValue"], tol["money"], f"{label}.ev")
    _assert_opt_close(got.average_profit, want["averageProfit"], tol["money"], f"{label}.avgProfit")
    _assert_opt_close(got.average_loss, want["averageLoss"], tol["money"], f"{label}.avgLoss")
    _assert_opt_close(got.reward_to_risk_ratio, want["rewardToRiskRatio"], tol["ratio"], f"{label}.rr")
    _assert_opt_close(got.kelly_fraction, want["kellyFraction"], tol["ratio"], f"{label}.kelly")
    assert got.greeks.delta == pytest.approx(want["greeks"]["delta"], abs=tol["greeks"])
    assert got.greeks.gamma == pytest.approx(want["greeks"]["gamma"], abs=tol["greeks"])
    assert got.greeks.theta == pytest.approx(want["greeks"]["theta"], abs=tol["greeks"])
    assert got.greeks.vega == pytest.approx(want["greeks"]["vega"], abs=tol["greeks"])
    assert got.greeks.rho == pytest.approx(want["greeks"]["rho"], abs=tol["greeks"])


def test_cross_language_metrics_fixtures():
    fx = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    tol = fx["tolerances"]
    market = _load_market(fx["market"])

    for c in fx["probabilityFixtures"]:
        params = _load_lognormal_params(c["params"])
        if c["kind"] == "above":
            got = probability_of_finishing_above(c["target"], params)
        elif c["kind"] == "below":
            got = probability_of_finishing_below(c["target"], params)
        else:
            upper = math.inf if c.get("upperInf") else c["upper"]
            got = probability_of_finishing_between(c["lower"], upper, params)
        assert got == pytest.approx(c["expected"], abs=tol["probability"]), c["name"]

    for c in fx["rewardToRiskFixtures"]:
        got = reward_to_risk_ratio(c["maxProfit"], c["maxLoss"])
        assert got == pytest.approx(c["expected"], abs=tol["ratio"])

    for c in fx["kellyFixtures"]:
        b = math.inf if c.get("winLossRatioInf") else c["winLossRatio"]
        got = kelly_fraction(c["probabilityOfWin"], b)
        assert got == pytest.approx(c["expected"], abs=tol["ratio"])

    for c in fx["annualizedReturnFixtures"]:
        got = annualized_return(
            c["totalReturn"],
            c["days"],
            AnnualizedReturnOptions(compounding=c["compounding"]),
        )
        assert got == pytest.approx(c["expected"], abs=tol["ratio"])

    for sf in fx["positionMetricsFixtures"]:
        pos = _load_position(sf["position"])
        base_got = calculate_position_metrics(pos, market)
        _assert_metrics_equal(base_got, sf["baseline"], tol, f"{sf['id']}.baseline")

        so = sf["scenarioOptions"]
        scen_got = calculate_position_metrics(
            pos,
            market,
            PositionMetricsOptions(
                spot=so.get("spot"),
                drift=so.get("drift"),
                volatility_shift=so.get("volatilityShift"),
            ),
        )
        _assert_metrics_equal(scen_got, sf["scenario"], tol, f"{sf['id']}.scenario")

    for mf in fx["marginFixtures"]:
        pos = _load_position(mf["position"])
        got_margin = calculate_margin_requirement(pos, market, MarginOptions(account="margin"))
        _assert_margin_equal(got_margin, mf["margin"], tol["margin"], f"{mf['id']}.margin")

        got_cash = calculate_margin_requirement(pos, market, MarginOptions(account="cash"))
        _assert_margin_equal(got_cash, mf["cash"], tol["margin"], f"{mf['id']}.cash")

    for sc in fx["specialMarginCases"]:
        pos = _load_position(sc["position"])
        opts = sc["options"]
        got = calculate_margin_requirement(
            pos,
            market,
            MarginOptions(
                account=opts.get("account", "margin"),
                broad_based_index=opts.get("broadBasedIndex", False),
                leverage_factor=opts.get("leverageFactor", 1.0),
                exercise_style=opts.get("exerciseStyle", "american"),
            ),
        )
        _assert_margin_equal(got, sc["expected"], tol["margin"], f"special.{sc['name']}")
