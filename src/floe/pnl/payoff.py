"""Exact piecewise-linear expiration payoff, break-evens, and bounds."""

from __future__ import annotations

import math
import sys
from collections.abc import Sequence

from dataclasses import dataclass
from typing import Literal

from floe.pnl.types import (
    PnLBound,
    PnLBreakEvens,
    PnLExpirationStatistics,
    PnLLeg,
    PnLOptionLeg,
    PnLRegion,
)

_RELATIVE_TOLERANCE = 1024.0 * sys.float_info.epsilon


@dataclass
class PayoffPiece:
    """P&L = intercept + slope * spot on [min, max], with constant sign (-1, 0, or 1)."""

    min: float
    max: float | None
    intercept: float
    slope: float
    sign: Literal[-1, 0, 1]


def _sign_int(x: float) -> Literal[-1, 0, 1]:
    if x > 0.0:
        return 1
    if x < 0.0:
        return -1
    return 0


def _append_region(regions: list[PnLRegion], min_val: float, max_val: float | None) -> None:
    if regions and regions[-1].max == min_val:
        regions[-1].max = max_val
    else:
        regions.append(PnLRegion(min=min_val, max=max_val))


class ExactPayoff:
    """Lazily cached exact expiration roots, statistics, and linear pieces."""

    __slots__ = ("_build_pieces", "_build_roots", "_build_stats", "_pieces", "_roots", "_stats")

    def __init__(self, build_roots, build_stats, build_pieces) -> None:
        self._build_roots = build_roots
        self._build_stats = build_stats
        self._build_pieces = build_pieces
        self._roots: PnLBreakEvens | None = None
        self._stats: PnLExpirationStatistics | None = None
        self._pieces: list[PayoffPiece] | None = None

    @property
    def roots(self) -> PnLBreakEvens:
        if self._roots is None:
            self._roots = self._build_roots()
        return self._roots

    @property
    def statistics(self) -> PnLExpirationStatistics:
        if self._stats is None:
            self._stats = self._build_stats()
        return self._stats

    @property
    def pieces(self) -> list[PayoffPiece]:
        if self._pieces is None:
            self._pieces = self._build_pieces()
        return self._pieces


def expiration_payoff(legs: Sequence[PnLLeg], fees: float) -> ExactPayoff:
    """Compute exact expiration roots and bounds for a same-expiration strategy."""
    constant = abs(fees)
    linear = 0.0
    final_slope = 0.0
    strikes: set[float] = set()

    for leg in legs:
        if leg.type == "stock":
            final_slope += leg.quantity
            linear += abs(leg.quantity)
            constant += abs(leg.quantity * leg.entry_price)
        else:
            assert isinstance(leg, PnLOptionLeg)
            mult = leg.multiplier if leg.multiplier is not None else 100.0
            units = leg.quantity * mult
            if leg.option_type == "call":
                final_slope += units
            linear += abs(units)
            constant += abs(units) * (leg.strike + leg.entry_price)
            strikes.add(leg.strike)

    xs = [0.0, *sorted(s for s in strikes if s != 0.0)]

    def tolerance(x: float) -> float:
        return _RELATIVE_TOLERANCE * (constant + linear * x)

    ys: list[float] = []
    for x in xs:
        y = -fees
        for leg in legs:
            if leg.type == "stock":
                y += leg.quantity * (x - leg.entry_price)
            else:
                assert isinstance(leg, PnLOptionLeg)
                mult = leg.multiplier if leg.multiplier is not None else 100.0
                payoff = max(0.0, x - leg.strike if leg.option_type == "call" else leg.strike - x)
                y += leg.quantity * mult * (payoff - leg.entry_price)
        ys.append(0.0 if abs(y) <= tolerance(x) else y)

    if abs(final_slope) <= _RELATIVE_TOLERANCE * linear:
        final_slope = 0.0
    last = len(xs) - 1

    def break_evens() -> PnLBreakEvens:
        prices: list[float] = []
        ranges: list[PnLRegion] = []
        for i in range(last + 1):
            x = xs[i]
            y = ys[i]
            if i < last:
                nxt = ys[i + 1]
                if y == 0.0 and nxt == 0.0:
                    _append_region(ranges, x, xs[i + 1])
                elif y == 0.0:
                    prices.append(x)
                elif nxt != 0.0 and (y < 0.0) != (nxt < 0.0):
                    prices.append(x + ((xs[i + 1] - x) * y) / (y - nxt))
            elif y == 0.0 and final_slope == 0.0:
                _append_region(ranges, x, None)
            elif y == 0.0:
                prices.append(x)
            elif final_slope != 0.0 and (y < 0.0) != (final_slope < 0.0):
                prices.append(x - y / final_slope)

        filtered = [
            x
            for x in prices
            if not any(x >= r.min and (r.max is None or x <= r.max) for r in ranges)
        ]
        return PnLBreakEvens(
            prices=filtered,
            ranges=ranges,
            domain=PnLRegion(min=0.0, max=None),
            method="analytic",
            complete=True,
            converged=True,
        )

    def extremum(sign: float) -> tuple[PnLBound, list[PnLRegion]]:
        if sign * final_slope > 0.0:
            return PnLBound(kind="unlimited"), []
        extreme = max((sign * y for y in ys), default=-math.inf)
        regions: list[PnLRegion] = []
        if extreme >= 0.0:
            def at(idx: int) -> bool:
                return abs(sign * ys[idx] - extreme) <= tolerance(xs[idx])

            for i in range(last + 1):
                if not at(i):
                    continue
                flat = at(i + 1) if i < last else final_slope == 0.0
                _append_region(regions, xs[i], (xs[i + 1] if i < last else None) if flat else xs[i])
        return PnLBound(kind="finite", amount=max(0.0, extreme)), regions

    def bounds() -> PnLExpirationStatistics:
        p_bound, p_regions = extremum(1.0)
        l_bound, l_regions = extremum(-1.0)
        return PnLExpirationStatistics(
            max_profit=p_bound,
            max_loss=l_bound,
            max_profit_regions=p_regions,
            max_loss_regions=l_regions,
        )

    def linear_pieces() -> list[PayoffPiece]:
        pieces: list[PayoffPiece] = []

        def push(min_val: float, max_val: float | None, x: float, y: float, slope: float, sgn: float) -> None:
            pieces.append(
                PayoffPiece(
                    min=min_val,
                    max=max_val,
                    intercept=y - slope * x,
                    slope=slope,
                    sign=_sign_int(sgn),
                )
            )

        for i in range(last):
            x, y, nxt = xs[i], ys[i], ys[i + 1]
            slope = (nxt - y) / (xs[i + 1] - x)
            if y != 0.0 and nxt != 0.0 and (y < 0.0) != (nxt < 0.0):
                root = x + ((xs[i + 1] - x) * y) / (y - nxt)
                push(x, root, x, y, slope, y)
                push(root, xs[i + 1], x, y, slope, nxt)
            else:
                push(x, xs[i + 1], x, y, slope, y if y != 0.0 else nxt)

        x, y = xs[last], ys[last]
        if y != 0.0 and final_slope != 0.0 and (y < 0.0) != (final_slope < 0.0):
            root = x - y / final_slope
            push(x, root, x, y, final_slope, y)
            push(root, None, x, y, final_slope, final_slope)
        else:
            push(x, None, x, y, final_slope, y if y != 0.0 else final_slope)
        return pieces

    return ExactPayoff(break_evens, bounds, linear_pieces)
