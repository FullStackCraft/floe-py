"""Cross-language mathematical consistency tests for price curves against canonical JSON fixtures."""

from __future__ import annotations

import json
from pathlib import Path
import pytest

from floe import (
    NormalizedOption,
    PnLMarketContext,
    PriceCurveOptions,
    PriceModel,
    PriceRange,
    calculate_price_curve,
)

FIXTURE_PATH = Path(__file__).parent / "fixtures" / "price_fixtures.json"


def _load_market(raw: dict) -> PnLMarketContext:
    return PnLMarketContext(
        spot=raw["spot"],
        as_of_timestamp=raw["asOfTimestamp"],
        risk_free_rate=raw["riskFreeRate"],
        dividend_yield=raw.get("dividendYield", 0.0),
    )


def _load_options(raw: dict) -> PriceCurveOptions:
    model_raw = raw.get("model")
    model = None
    if model_raw is not None:
        calls = None
        if "callOptions" in model_raw:
            calls = [
                NormalizedOption(
                    strike=c["strike"],
                    option_type=c["optionType"],
                    underlying=c["underlying"],
                    expiration_timestamp=c["expirationTimestamp"],
                    bid=c["bid"],
                    ask=c["ask"],
                    mark=c.get("mark", c["bid"]),
                )
                for c in model_raw["callOptions"]
            ]
        model = PriceModel(kind=model_raw["kind"], drift=model_raw.get("drift"), call_options=calls)

    pr_raw = raw.get("priceRange")
    price_range = PriceRange(min=pr_raw["min"], max=pr_raw["max"], points=pr_raw["points"]) if pr_raw else None
    return PriceCurveOptions(
        evaluation_timestamp=raw["evaluationTimestamp"],
        volatility=raw.get("volatility"),
        model=model,
        spots=raw.get("spots"),
        price_range=price_range,
    )


def test_cross_language_price_fixtures():
    fx = json.loads(FIXTURE_PATH.read_text(encoding="utf-8"))
    tol = fx["tolerances"]

    for c in fx["cases"]:
        name = c["name"]
        got = calculate_price_curve(_load_market(c["market"]), _load_options(c["options"]))
        want = c["expected"]

        assert got.model == want["model"], name
        assert got.mean == pytest.approx(want["mean"], abs=tol["moment"]), f"{name}.mean"
        assert got.median == pytest.approx(want["median"], abs=tol["quantile"]), f"{name}.median"
        assert got.standard_deviation == pytest.approx(want["standardDeviation"], abs=tol["moment"]), f"{name}.stdDev"
        assert got.covered_probability == pytest.approx(want["coveredProbability"], abs=tol["cdf"]), f"{name}.covered"

        for got_iv, key in (
            (got.expected_moves.one_sigma, "oneSigma"),
            (got.expected_moves.two_sigma, "twoSigma"),
            (got.expected_moves.three_sigma, "threeSigma"),
        ):
            want_iv = want["expectedMoves"][key]
            assert got_iv.lower == pytest.approx(want_iv["lower"], abs=tol["quantile"]), f"{name}.{key}.lower"
            assert got_iv.upper == pytest.approx(want_iv["upper"], abs=tol["quantile"]), f"{name}.{key}.upper"
            assert got_iv.probability == pytest.approx(want_iv["probability"], abs=tol["cdf"]), f"{name}.{key}.prob"

        if want.get("diagnostics") is not None:
            assert got.diagnostics is not None
            assert got.diagnostics.raw_mass == pytest.approx(want["diagnostics"]["rawMass"], abs=tol["cdf"])
            assert got.diagnostics.clipped_strikes == want["diagnostics"]["clippedStrikes"]

        assert len(got.points) == len(want["points"]), f"{name}.points len"
        for gp, wp in zip(got.points, want["points"]):
            assert gp.spot == pytest.approx(wp["spot"], abs=tol["quantile"])
            assert gp.density == pytest.approx(wp["density"], abs=tol["density"])
            assert gp.cdf == pytest.approx(wp["cdf"], abs=tol["cdf"])
