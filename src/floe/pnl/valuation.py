"""Position valuation, scenario compilation, Greeks, and sensitivities."""

from __future__ import annotations

import math
from array import array
from collections.abc import Callable

from floe.blackscholes import calculate_greeks, discounted_price, intrinsic_value
from floe.pnl.grid import MIN_POSITIVE_FLOAT, finite, sorted_unique
from floe.pnl.types import (
    PnLFloat64Array,
    PnLGreeks,
    PnLHorizon,
    PnLLeg,
    PnLLegResult,
    PnLMarketContext,
    PnLOptionLeg,
    PnLOutputOptions,
    PnLPoint,
    PnLPosition,
    PnLScenario,
    PnLScenarioMetadata,
    PnLScenarioSensitivities,
    PnLSmileResult,
    PnLStockLeg,
    PnLVolatilityModel,
)
from floe.pnl.volatility import baseline_iv, index_smiles, prepare_volatility, validate_model
from floe.types import DAYS_PER_YEAR, MILLISECONDS_PER_YEAR, BlackScholesParams


def _sensitivities(pnl_fn: Callable[[float], float], spot: float) -> PnLScenarioSensitivities:
    bump = max(spot, 1.0) * 1e-4
    mid = pnl_fn(spot)
    if spot >= bump:
        up = pnl_fn(spot + bump)
        down = pnl_fn(spot - bump)
        return PnLScenarioSensitivities(
            delta=(up - down) / (2.0 * bump),
            gamma=(up - 2.0 * mid + down) / (bump * bump),
            bump=bump,
        )
    one = pnl_fn(spot + bump)
    two = pnl_fn(spot + 2.0 * bump)
    return PnLScenarioSensitivities(
        delta=(4.0 * one - 3.0 * mid - two) / (2.0 * bump),
        gamma=(mid - 2.0 * one + two) / (bump * bump),
        bump=bump,
    )


def _edge_greeks(
    leg: PnLOptionLeg,
    spot: float,
    ds: float,
    dk: float,
    t: float,
    r: float,
    q: float,
) -> PnLGreeks:
    sign = 1.0 if leg.option_type == "call" else -1.0
    diff = sign * (spot * ds - dk)
    weight = 0.5 if diff == 0.0 else (1.0 if diff > 0.0 else 0.0)
    return PnLGreeks(
        delta=sign * ds * weight,
        gamma=0.0,
        vega=0.0,
        theta=0.0 if t == 0.0 else (sign * weight * (q * spot * ds - r * dk)) / DAYS_PER_YEAR,
        rho=sign * weight * t * dk * 0.01,
    )


class CompiledSlice:
    __slots__ = ("metadata", "pnl", "point")

    def __init__(self, metadata: PnLScenarioMetadata, pnl_fn, point_fn) -> None:
        self.metadata = metadata
        self.pnl = pnl_fn
        self.point = point_fn


class Valuation:
    """Immutable snapshot of a position and market context."""

    __slots__ = (
        "_book",
        "_prepared_legs",
        "earliest",
        "fees",
        "horizon",
        "id",
        "legs",
        "market",
        "strikes",
        "symbol",
        "total_entry_cost",
    )

    def __init__(self, position: PnLPosition, input_market: PnLMarketContext) -> None:
        spot = finite(input_market.spot, "reference spot", 0.0)
        as_of = int(round(finite(input_market.as_of_timestamp, "reference time")))
        r = finite(input_market.risk_free_rate, "interest rate")
        q = finite(input_market.dividend_yield if input_market.dividend_yield is not None else 0.0, "dividend yield")

        self.market = PnLMarketContext(
            spot=spot,
            as_of_timestamp=as_of,
            risk_free_rate=r,
            dividend_yield=q,
        )
        self.id = position.id
        self.symbol = position.symbol
        self.fees = finite(position.fees if position.fees is not None else 0.0, "fees", 0.0)
        if not position.legs:
            raise ValueError("Position requires legs")

        self._book = index_smiles(input_market.iv_surfaces or [], float(as_of))

        prepared: list[tuple[PnLLeg, float, object]] = []
        frozen_legs: list[PnLLeg] = []
        option_strikes: list[float] = []
        option_expiries: list[int] = []
        total_cost = 0.0

        for input_leg in position.legs:
            entry_price = finite(input_leg.entry_price, "entry price", 0.0)
            quantity = finite(input_leg.quantity, "quantity")
            if quantity == 0.0:
                raise ValueError("Zero quantity leg")

            if getattr(input_leg, "type", None) == "stock":
                stock_leg = PnLStockLeg(
                    quantity=quantity,
                    entry_price=entry_price,
                    id=input_leg.id,
                )
                prepared.append((stock_leg, quantity, None))
                frozen_legs.append(stock_leg)
                total_cost += quantity * entry_price
                continue

            if getattr(input_leg, "type", None) != "option" or getattr(input_leg, "option_type", None) not in ("call", "put"):
                raise ValueError("Invalid leg type")

            assert isinstance(input_leg, PnLOptionLeg)
            strike = finite(input_leg.strike, "strike", MIN_POSITIVE_FLOAT)
            exp_ts = int(round(finite(input_leg.expiration_timestamp, "expiration", float(as_of))))
            iv = (
                finite(input_leg.implied_volatility, "leg IV", 0.0)
                if input_leg.implied_volatility is not None
                else None
            )
            mult = (
                finite(input_leg.multiplier, "multiplier", MIN_POSITIVE_FLOAT)
                if input_leg.multiplier is not None
                else 100.0
            )
            opt_leg = PnLOptionLeg(
                option_type=input_leg.option_type,
                strike=strike,
                expiration_timestamp=exp_ts,
                quantity=quantity,
                entry_price=entry_price,
                implied_volatility=iv,
                multiplier=input_leg.multiplier if input_leg.multiplier is None else mult,
                id=input_leg.id,
            )
            units = quantity * mult
            vol_fn = prepare_volatility(opt_leg, self.market, self._book)
            prepared.append((opt_leg, units, vol_fn))
            frozen_legs.append(opt_leg)
            option_strikes.append(strike)
            option_expiries.append(exp_ts)
            total_cost += units * entry_price

        self._prepared_legs = prepared
        self.legs = frozen_legs
        self.strikes = sorted_unique(option_strikes)
        sorted_expiries = sorted(set(option_expiries))
        self.earliest: int | None = sorted_expiries[0] if sorted_expiries else None
        self.total_entry_cost = total_cost
        self.horizon: PnLHorizon = (
            "frontExpiration"
            if len(sorted_expiries) > 1
            else ("stock" if self.earliest is None else "expiration")
        )

    def compile(self, scenario: PnLScenario | None = None) -> CompiledSlice:
        scen = scenario if scenario is not None else PnLScenario()
        raw_eval = scen.evaluation_timestamp if scen.evaluation_timestamp is not None else self.market.as_of_timestamp
        timestamp = finite(raw_eval, "evaluation time", float(self.market.as_of_timestamp))
        if self.earliest is not None and timestamp > float(self.earliest):
            raise ValueError("Evaluation after earliest expiration")
        shift = finite(scen.volatility_shift if scen.volatility_shift is not None else 0.0, "IV shift")
        if scen.volatility_model is not None:
            validate_model(scen.volatility_model)

        vol_model_meta = (
            PnLVolatilityModel(kind="custom")
            if scen.volatility_resolver is not None
            else (
                PnLVolatilityModel(
                    kind=scen.volatility_model.kind,
                    beta_return=scen.volatility_model.beta_return,
                    beta_abs_return=scen.volatility_model.beta_abs_return,
                    skew=scen.volatility_model.skew,
                    curvature=scen.volatility_model.curvature,
                    annual_drift=scen.volatility_model.annual_drift,
                )
                if scen.volatility_model is not None
                else PnLVolatilityModel(kind="constant")
            )
        )

        metadata = PnLScenarioMetadata(
            position_id=self.id,
            symbol=self.symbol,
            reference_spot=self.market.spot,
            reference_timestamp=self.market.as_of_timestamp,
            evaluation_timestamp=int(round(timestamp)),
            earliest_expiration=self.earliest,
            horizon=self.horizon,
            remaining_years=(
                None if self.earliest is None else (float(self.earliest) - timestamp) / MILLISECONDS_PER_YEAR
            ),
            volatility_shift=shift,
            volatility_model=vol_model_meta,
        )

        r = self.market.risk_free_rate
        q = self.market.dividend_yield
        terms = []

        for leg, units, vol_fn in self._prepared_legs:
            t = (float(leg.expiration_timestamp) - timestamp) / MILLISECONDS_PER_YEAR if leg.type == "option" else 0.0  # type: ignore[union-attr]
            iv = vol_fn(scen, timestamp, t) if t > 0.0 else None  # type: ignore[misc]
            sqrt_t = math.sqrt(t)
            ds = math.exp(-q * t)
            dk = leg.strike * math.exp(-r * t) if leg.type == "option" else 0.0  # type: ignore[union-attr]
            std = iv * sqrt_t if isinstance(iv, float) else 0.0

            if leg.type == "stock":
                def make_stock_price():
                    return lambda s, sigma=None: s

                price_fn = make_stock_price()
            elif t == 0.0:
                assert isinstance(leg, PnLOptionLeg)
                def make_exp_price(k: float, opt_type):
                    return lambda s, sigma=None: intrinsic_value(s, k, opt_type)

                price_fn = make_exp_price(leg.strike, leg.option_type)
            else:
                assert isinstance(leg, PnLOptionLeg)
                def make_opt_price(ds_v: float, dk_v: float, sqrt_t_v: float, std_v: float, iv_v, opt_type):
                    if callable(iv_v):
                        return lambda s, sigma=None: discounted_price(
                            s * ds_v,
                            dk_v,
                            (sigma if sigma is not None else iv_v(s)) * sqrt_t_v,
                            opt_type,
                        )
                    return lambda s, sigma=None: discounted_price(s * ds_v, dk_v, std_v, opt_type)

                price_fn = make_opt_price(ds, dk, sqrt_t, std, iv, leg.option_type)

            terms.append((leg, units, iv, t, ds, dk, price_fn))

        fees = self.fees
        total_entry_cost = self.total_entry_cost

        def pnl_fn(spot: float) -> float:
            total = -fees
            for leg, units, _iv, _t, _ds, _dk, price_fn in terms:
                total += units * (price_fn(spot) - leg.entry_price)
            return total

        def point_fn(spot: float, flags: PnLOutputOptions) -> PnLPoint:
            legs_out: list[PnLLegResult] | None = [] if flags.include_leg_breakdown else None
            greeks_out: PnLGreeks | None = PnLGreeks() if flags.include_greeks else None
            pnl_val = -fees
            pos_val = 0.0

            for leg_idx, (leg, units, term_iv, t, ds, dk, price_fn) in enumerate(terms):
                iv_val = term_iv(spot) if callable(term_iv) else term_iv
                price = price_fn(spot, iv_val)
                val = units * price
                profit = units * (price - leg.entry_price)
                pnl_val += profit
                pos_val += val

                if legs_out is not None:
                    legs_out.append(
                        PnLLegResult(
                            leg_index=leg_idx,
                            leg_id=leg.id,
                            theoretical_price=price,
                            position_value=val,
                            pnl=profit,
                            implied_volatility=iv_val,
                            time_to_expiry=t if leg.type == "option" else None,
                        )
                    )

                if greeks_out is not None:
                    if leg.type == "stock":
                        greeks_out.delta += units
                    else:
                        assert isinstance(leg, PnLOptionLeg)
                        if t and iv_val and spot:
                            bs_g = calculate_greeks(
                                BlackScholesParams(
                                    spot=spot,
                                    strike=leg.strike,
                                    time_to_expiry=t,
                                    volatility=iv_val,
                                    risk_free_rate=r,
                                    dividend_yield=q,
                                    option_type=leg.option_type,
                                )
                            )
                            greeks_out.delta += units * bs_g.delta
                            greeks_out.gamma += units * bs_g.gamma
                            greeks_out.theta += units * bs_g.theta
                            greeks_out.vega += units * bs_g.vega
                            greeks_out.rho += units * bs_g.rho
                        else:
                            eg = _edge_greeks(leg, spot, ds, dk, t, r, q)
                            greeks_out.delta += units * eg.delta
                            greeks_out.gamma += units * eg.gamma
                            greeks_out.theta += units * eg.theta
                            greeks_out.vega += units * eg.vega
                            greeks_out.rho += units * eg.rho

            sens_out = _sensitivities(pnl_fn, spot) if flags.include_greeks else None
            return PnLPoint(
                spot=spot,
                position_value=pos_val,
                pnl=pnl_val,
                total_entry_cost=total_entry_cost,
                legs=legs_out,
                greeks=greeks_out,
                scenario_sensitivities=sens_out,
            )

        return CompiledSlice(metadata, pnl_fn, point_fn)

    def resolve_smile(
        self,
        leg_index: int,
        strikes: PnLFloat64Array,
        scenario: PnLScenario | None = None,
    ) -> PnLSmileResult:
        if not isinstance(leg_index, int) or isinstance(leg_index, bool) or leg_index < 0 or leg_index >= len(self.legs):
            raise ValueError("Expected an option leg index")
        leg = self.legs[leg_index]
        if leg.type != "option":
            raise ValueError("Expected an option leg index")
        assert isinstance(leg, PnLOptionLeg)

        scen = scenario if scenario is not None else PnLScenario()
        raw_eval = scen.evaluation_timestamp if scen.evaluation_timestamp is not None else self.market.as_of_timestamp
        timestamp = finite(raw_eval, "evaluation time", float(self.market.as_of_timestamp))
        if self.earliest is not None and timestamp > float(self.earliest):
            raise ValueError("Evaluation after earliest expiration")
        finite(scen.volatility_shift if scen.volatility_shift is not None else 0.0, "IV shift")
        if scen.volatility_model is not None:
            validate_model(scen.volatility_model)

        t = (float(leg.expiration_timestamp) - timestamp) / MILLISECONDS_PER_YEAR
        if t == 0.0:
            raise ValueError("Expired options have no scenario IV")
        spot = finite(scen.spot if scen.spot is not None else self.market.spot, "spot", 0.0)

        ivs = array("d", [0.0]) * len(strikes)
        for i, k in enumerate(strikes):
            target = PnLOptionLeg(
                option_type=leg.option_type,
                strike=k,
                expiration_timestamp=leg.expiration_timestamp,
                quantity=leg.quantity,
                entry_price=leg.entry_price,
                implied_volatility=leg.implied_volatility,
                multiplier=leg.multiplier,
                id=leg.id,
            )
            iv = prepare_volatility(target, self.market, self._book)(scen, timestamp, t)
            ivs[i] = iv(spot) if callable(iv) else iv

        return PnLSmileResult(strikes=strikes, implied_volatilities=ivs)

    def reference_volatility(self) -> float | None:
        max_iv: float | None = None
        for leg in self.legs:
            if leg.type != "option":
                continue
            assert isinstance(leg, PnLOptionLeg)
            iv = baseline_iv(leg, float(self.market.as_of_timestamp), self._book)
            if iv is not None and math.isfinite(iv) and (max_iv is None or iv > max_iv):
                max_iv = iv
        return max_iv
