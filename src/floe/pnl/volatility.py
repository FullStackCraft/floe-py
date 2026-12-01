"""Volatility surface indexing and scenario volatility resolution."""

from __future__ import annotations

import math
from collections.abc import Callable, Sequence
from dataclasses import dataclass

from floe.hedgeflow import interpolate_iv_at_strike
from floe.pnl.grid import MIN_POSITIVE_FLOAT, coordinates, finite
from floe.pnl.types import (
    PnLMarketContext,
    PnLOptionLeg,
    PnLScenario,
    PnLVolatilityContext,
    PnLVolatilityModel,
)
from floe.types import MILLISECONDS_PER_YEAR, IVSurface, OptionType

_VALID_MODELS = ("constant", "stickyStrike", "stickyMoneyness", "dynamic", "coupled")


@dataclass(frozen=True)
class _Smile:
    years: float
    strikes: list[float]
    ivs: list[float]


SmileBook = dict[OptionType, list[_Smile]]


def index_smiles(surfaces: Sequence[IVSurface], as_of: float) -> SmileBook:
    """Snapshot legacy percentage IV surfaces once per option side."""
    book: SmileBook = {"call": [], "put": []}
    for surface in surfaces:
        exp_date = finite(surface.expiration_date, "surface expiration")
        years = (exp_date - as_of) / MILLISECONDS_PER_YEAR
        if years <= 0.0:
            continue
        strikes = list(coordinates(surface.strikes, "surface strikes", MIN_POSITIVE_FLOAT))
        source_ivs = surface.smoothed_ivs if len(surface.smoothed_ivs) > 0 else surface.raw_ivs
        if len(strikes) != len(source_ivs) or surface.put_call not in ("call", "put"):
            raise ValueError("Invalid IV surface")
        ivs = [finite(iv, "surface IV", 0.0) / 100.0 for iv in source_ivs]
        book[surface.put_call].append(_Smile(years=years, strikes=strikes, ivs=ivs))

    for smiles in book.values():
        smiles.sort(key=lambda s: s.years)
        for i in range(1, len(smiles)):
            if smiles[i].years == smiles[i - 1].years:
                raise ValueError("Duplicate smile expiration")
    return book


def _smile_at(smiles: list[_Smile], years: float) -> Callable[[float], float] | None:
    if not smiles:
        return None
    upper_idx = len(smiles) - 1
    for i, s in enumerate(smiles):
        if s.years >= years:
            upper_idx = i
            break
    lower_idx = max(0, upper_idx - 1)
    upper = smiles[upper_idx]
    lower = smiles[lower_idx]

    if years >= upper.years or upper_idx == lower_idx:
        return lambda k: interpolate_iv_at_strike(upper.strikes, upper.ivs, k)

    weight = (years - lower.years) / (upper.years - lower.years)

    def interp(k: float) -> float:
        lo = interpolate_iv_at_strike(lower.strikes, lower.ivs, k)
        hi = interpolate_iv_at_strike(upper.strikes, upper.ivs, k)
        return math.sqrt(((1.0 - weight) * lower.years * lo * lo + weight * upper.years * hi * hi) / years)

    return interp


def validate_model(model: PnLVolatilityModel) -> None:
    if model.kind not in _VALID_MODELS:
        raise ValueError("Unknown volatility model")
    if model.kind in ("dynamic", "coupled"):
        for v in (model.beta_return, model.beta_abs_return, model.skew, model.curvature, model.annual_drift):
            if v is not None:
                finite(v, "volatility coefficient")


def baseline_iv(leg: PnLOptionLeg, market_as_of: float, book: SmileBook) -> float | None:
    if leg.implied_volatility is not None:
        return leg.implied_volatility
    years = (leg.expiration_timestamp - market_as_of) / MILLISECONDS_PER_YEAR
    ref = _smile_at(book[leg.option_type], years)
    return ref(leg.strike) if ref is not None else None


def prepare_volatility(
    leg: PnLOptionLeg,
    market: PnLMarketContext,
    book: SmileBook,
) -> Callable[[PnLScenario, float, float], float | Callable[[float], float]]:
    years = (leg.expiration_timestamp - market.as_of_timestamp) / MILLISECONDS_PER_YEAR
    smiles = book[leg.option_type]
    reference = _smile_at(smiles, years)
    base: float | None = leg.implied_volatility
    if base is None and reference is not None:
        base = reference(leg.strike)

    ref_spot = market.spot
    ref_ts = market.as_of_timestamp

    def resolve(scenario: PnLScenario, timestamp: float, time_to_expiry: float) -> float | Callable[[float], float]:
        model = scenario.volatility_model or PnLVolatilityModel(kind="constant")
        shift = scenario.volatility_shift if scenario.volatility_shift is not None else 0.0

        def shifted(iv: float) -> float:
            return max(0.0, finite(iv + shift, "resolved IV"))

        elapsed_time = (timestamp - ref_ts) / MILLISECONDS_PER_YEAR
        resolver = scenario.volatility_resolver
        if resolver is not None:
            eval_ts_int = int(round(timestamp))
            return lambda scenario_spot: shifted(
                resolver(
                    PnLVolatilityContext(
                        leg=leg,
                        base_iv=base,
                        reference_spot=ref_spot,
                        scenario_spot=scenario_spot,
                        reference_timestamp=ref_ts,
                        evaluation_timestamp=eval_ts_int,
                        time_to_expiry=time_to_expiry,
                        elapsed_time=elapsed_time,
                    )
                )
            )

        if base is None:
            label = leg.id if leg.id is not None else leg.strike
            raise ValueError(f"Missing IV for option leg {label}")

        baseline = base
        if model.kind == "constant":
            return shifted(baseline)

        if model.kind in ("stickyStrike", "stickyMoneyness") and reference is None:
            raise ValueError("Sticky volatility models require an IV surface for this option side")
        if model.kind == "stickyStrike":
            assert reference is not None
            return shifted(reference(leg.strike))

        if ref_spot <= 0.0:
            raise ValueError("Relative volatility models require a positive reference spot")

        def equivalent_strike(spot: float) -> float:
            return math.inf if spot == 0.0 else leg.strike * (ref_spot / spot)

        if model.kind == "stickyMoneyness":
            assert reference is not None
            return lambda spot: shifted(reference(equivalent_strike(spot)))

        if model.kind not in ("dynamic", "coupled"):
            raise ValueError("Unexpected volatility model")

        dyn_smile = _smile_at(smiles, time_to_expiry) if model.kind == "dynamic" else None
        b_ret = model.beta_return or 0.0
        b_abs = model.beta_abs_return or 0.0
        skew = model.skew or 0.0
        curv = model.curvature or 0.0
        drift = (model.annual_drift or 0.0) * elapsed_time
        log_k_over_s0 = math.log(leg.strike / ref_spot)

        def coupled_or_dynamic(spot: float) -> float:
            log_return = math.log(max(spot / ref_spot, 1e-8))
            m = log_k_over_s0 - log_return
            iv = dyn_smile(equivalent_strike(spot)) if dyn_smile is not None else baseline
            return shifted(iv + b_ret * log_return + b_abs * abs(log_return) + skew * m + curv * m * m + drift)

        return coupled_or_dynamic

    return resolve
