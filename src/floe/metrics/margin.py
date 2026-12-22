"""Strategy-based initial margin under Cboe Rule 10.3 and Regulation T."""

from __future__ import annotations

from dataclasses import dataclass, field
import datetime as dt
from typing import Literal

from floe.blackscholes import intrinsic_value
from floe.pnl.grid import MIN_POSITIVE_FLOAT, finite
from floe.pnl.types import PnLMarketContext, PnLOptionLeg, PnLPosition
from floe.pnl.valuation import Valuation
from floe.types import OptionType

MarginAccount = Literal["margin", "cash"]
ExerciseStyle = Literal["american", "european"]
MarginRule = Literal[
    "longOption",
    "longOptionMarginable",
    "longStock",
    "shortStock",
    "coveredCall",
    "coveredPut",
    "uncoveredCall",
    "uncoveredPut",
    "uncoveredStraddle",
    "cashSecuredPut",
    "spread",
]


@dataclass(frozen=True)
class MarginOptions:
    """Account and underlying parameters for `calculate_margin_requirement`."""

    account: MarginAccount = "margin"
    broad_based_index: bool = False
    leverage_factor: float = 1.0
    exercise_style: ExerciseStyle = "american"


@dataclass
class MarginComponent:
    """One matched margin rule, its leg indices, and its initial requirement."""

    rule: MarginRule
    legs: list[int]
    amount: float


@dataclass
class MarginRequirement:
    """Strategy-based initial margin calculation result."""

    permitted: bool
    initial_requirement: float | None
    short_proceeds: float
    proceeds_applied: float
    net_requirement: float | None
    components: list[MarginComponent] = field(default_factory=list)
    reason: str | None = None


@dataclass
class _Lot:
    leg: int
    opt_type: OptionType
    long: bool
    strike: float
    expiration: int
    units: float
    price: float


def _add_utc_months(timestamp_ms: int, months: int) -> int:
    sec, ms = divmod(timestamp_ms, 1000)
    d = dt.datetime.fromtimestamp(sec, tz=dt.timezone.utc)
    total_months = d.year * 12 + (d.month - 1) + months
    new_year, zero_month = divmod(total_months, 12)
    base = dt.datetime(new_year, zero_month + 1, 1, d.hour, d.minute, d.second, tzinfo=dt.timezone.utc)
    shifted = base + dt.timedelta(days=d.day - 1)
    return int(shifted.timestamp()) * 1000 + ms


def _max_potential_loss(lots: list[_Lot]) -> float:
    worst = 0.0
    for price in {l.strike for l in lots}:
        val = sum((1.0 if l.long else -1.0) * l.units * intrinsic_value(price, l.strike, l.opt_type) for l in lots)
        worst = min(worst, val)
    return -worst


def _pair(shorts: list[_Lot], longs: list[_Lot]) -> list[_Lot]:
    matched: list[_Lot] = []
    order = sorted(shorts, key=lambda l: (-l.expiration, l.strike))
    for short in order:
        while short.units > 0.0:
            best: _Lot | None = None
            for long in longs:
                if long.opt_type != short.opt_type or long.units <= 0.0 or long.expiration < short.expiration:
                    continue
                if (
                    best is None
                    or long.expiration < best.expiration
                    or (
                        long.expiration == best.expiration
                        and abs(long.strike - short.strike) < abs(best.strike - short.strike)
                    )
                ):
                    best = long
            if best is None:
                break
            units = min(short.units, best.units)
            matched.append(_Lot(short.leg, short.opt_type, short.long, short.strike, short.expiration, units, short.price))
            matched.append(_Lot(best.leg, best.opt_type, best.long, best.strike, best.expiration, units, best.price))
            short.units -= units
            best.units -= units
    return matched


def calculate_margin_requirement(
    position: PnLPosition,
    market: PnLMarketContext,
    options: MarginOptions | None = None,
) -> MarginRequirement:
    """Strategy-based initial margin under Cboe Rule 10.3 and Regulation T."""
    v = Valuation(position, market)
    account = options.account if options is not None else "margin"
    if account not in ("margin", "cash"):
        raise ValueError("Invalid account")
    style = options.exercise_style if options is not None else "american"
    if style not in ("american", "european"):
        raise ValueError("Invalid exercise style")
    lev_raw = options.leverage_factor if options is not None else 1.0
    leverage = finite(lev_raw, "leverage factor", MIN_POSITIVE_FLOAT)
    broad_based = bool(options.broad_based_index) if options is not None else False

    rate = (0.15 if broad_based else 0.2) * leverage
    floor = 0.1 * leverage
    spot = v.market.spot
    nine_months = _add_utc_months(v.market.as_of_timestamp, 9)

    lots: list[_Lot] = []
    stock: list[tuple[int, float, float]] = []
    short_proceeds = 0.0

    for i, leg in enumerate(v.legs):
        if leg.type == "stock":
            stock.append((i, leg.quantity, leg.entry_price))
            if leg.quantity < 0.0:
                short_proceeds -= leg.quantity * leg.entry_price
            continue
        assert isinstance(leg, PnLOptionLeg)
        mult = leg.multiplier if leg.multiplier is not None else 100.0
        units = abs(leg.quantity) * mult
        is_long = leg.quantity > 0.0
        lots.append(_Lot(i, leg.option_type, is_long, leg.strike, leg.expiration_timestamp, units, leg.entry_price))
        if not is_long:
            short_proceeds += units * leg.entry_price

    one_expiration = len({l.expiration for l in lots}) <= 1

    def uncovered(l: _Lot) -> float:
        otm = max(0.0, l.strike - spot if l.opt_type == "call" else spot - l.strike)
        floor_base = spot if l.opt_type == "call" else l.strike
        return l.price + max(rate * spot - otm, floor * floor_base)

    def uncovered_shorts(shorts_in: list[_Lot], out_components: list[MarginComponent] | None = None) -> float:
        def side(opt_type: OptionType):
            items = [[lot, lot.units, uncovered(lot)] for lot in shorts_in if lot.opt_type == opt_type and lot.units > 0.0]
            items.sort(key=lambda x: -x[2])  # type: ignore[operator]
            return items

        calls = side("call")
        puts = side("put")
        total = 0.0

        def add(rule: MarginRule, leg_indices: list[int], amount: float) -> None:
            nonlocal total
            total += amount
            if out_components is not None:
                out_components.append(MarginComponent(rule=rule, legs=leg_indices, amount=amount))

        i = j = 0
        while i < len(calls) and j < len(puts):
            c_lot, c_units, c_need = calls[i]
            p_lot, p_units, p_need = puts[j]
            units = min(c_units, p_units)  # type: ignore[type-var]
            per_unit = c_need + p_lot.price if c_need >= p_need else p_need + c_lot.price  # type: ignore[union-attr,operator]
            add("uncoveredStraddle", [c_lot.leg, p_lot.leg], units * per_unit)  # type: ignore[union-attr,operator]
            calls[i][1] -= units  # type: ignore[operator]
            puts[j][1] -= units  # type: ignore[operator]
            if not calls[i][1]:
                i += 1
            if not puts[j][1]:
                j += 1

        for k in range(i, len(calls)):
            c_lot, c_units, c_need = calls[k]
            add("uncoveredCall", [c_lot.leg], c_units * c_need)  # type: ignore[union-attr,operator]
        for k in range(j, len(puts)):
            p_lot, p_units, p_need = puts[k]
            add("uncoveredPut", [p_lot.leg], p_units * p_need)  # type: ignore[union-attr,operator]
        return total

    def assess(spreads: bool) -> tuple[bool, str | None, float, float, list[MarginComponent]]:
        components: list[MarginComponent] = []
        total = 0.0
        withheld = 0.0

        def add(rule: MarginRule, leg_indices: list[int], amount: float) -> None:
            nonlocal total
            components.append(MarginComponent(rule=rule, legs=leg_indices, amount=amount))
            total += amount

        call_cover = put_cover = 0.0
        for s_leg, s_units, s_price in stock:
            if s_units > 0.0:
                add("longStock", [s_leg], s_units * s_price * (1.0 if account == "cash" else 0.5))
                call_cover += s_units
            else:
                if account == "cash":
                    return False, "Short stock is not permitted in a cash account", 0.0, 0.0, []
                add("shortStock", [s_leg], -s_units * s_price * 1.5)
                put_cover -= s_units

        shorts = [_Lot(l.leg, l.opt_type, l.long, l.strike, l.expiration, l.units, l.price) for l in lots if not l.long]
        longs = [_Lot(l.leg, l.opt_type, l.long, l.strike, l.expiration, l.units, l.price) for l in lots if l.long]
        shorts.sort(key=lambda l: -uncovered(l))

        for lot in shorts:
            is_call = lot.opt_type == "call"
            units = min(call_cover if is_call else put_cover, lot.units)
            if not (units > 0.0):
                continue
            cover = [s_leg for s_leg, s_units, _p in stock if (s_units > 0.0 if is_call else s_units < 0.0)]
            add("coveredCall" if is_call else "coveredPut", [*cover, lot.leg], 0.0)
            lot.units -= units
            if is_call:
                call_cover -= units
            else:
                put_cover -= units

        if spreads and (account == "margin" or (style == "european" and one_expiration)):
            group = _pair([l for l in shorts if l.units > 0.0], longs)
            if group:
                loss = _max_potential_loss(group)
                short_side = [_Lot(l.leg, l.opt_type, l.long, l.strike, l.expiration, l.units, l.price) for l in group if not l.long]
                add(
                    "spread",
                    sorted({l.leg for l in group}),
                    min(uncovered_shorts(short_side), loss) if account == "margin" else loss,
                )
                for l in group:
                    if l.long:
                        add("longOption", [l.leg], l.units * l.price)

        rest = [l for l in shorts if l.units > 0.0]
        if account == "cash":
            for l in rest:
                if l.opt_type == "call":
                    return False, "Uncovered calls are not permitted in a cash account", 0.0, 0.0, []
                add("cashSecuredPut", [l.leg], l.units * l.strike)
                withheld += l.units * l.price
        else:
            total += uncovered_shorts(rest, components)

        for l in longs:
            if not (l.units > 0.0):
                continue
            marginable = account == "margin" and l.expiration > nine_months
            add(
                "longOptionMarginable" if marginable else "longOption",
                [l.leg],
                l.units * l.price * (0.75 if marginable else 1.0),
            )

        return True, None, total, withheld, components

    treatments = [assess(True), assess(False)]
    allowed = [t for t in treatments if t[0]]
    if not allowed:
        return MarginRequirement(
            permitted=False,
            reason=treatments[-1][1],
            initial_requirement=None,
            short_proceeds=short_proceeds,
            proceeds_applied=0.0,
            net_requirement=None,
            components=[],
        )

    best = allowed[0]
    for cand in allowed[1:]:
        if cand[2] < best[2]:
            best = cand
    proceeds_applied = short_proceeds - best[3]
    return MarginRequirement(
        permitted=True,
        initial_requirement=best[2],
        short_proceeds=short_proceeds,
        proceeds_applied=proceeds_applied,
        net_requirement=max(0.0, best[2] - proceeds_applied),
        components=best[4],
    )
