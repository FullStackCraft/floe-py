"""P&L curve construction, root integration, and summary statistics."""

from __future__ import annotations

import math

from floe.pnl.breakeven import numerical_roots
from floe.pnl.grid import build_grid, coordinates, sorted_unique
from floe.pnl.payoff import ExactPayoff, expiration_payoff
from floe.pnl.types import (
    PnLBound,
    PnLBreakEvens,
    PnLCurveMetadata,
    PnLCurveOptions,
    PnLExpirationStatistics,
    PnLFloat64Array,
    PnLPoint,
    PnLPriceRange,
    PnLRegion,
    PnLSampledStatistics,
    PnLScenario,
)
from floe.pnl.valuation import Valuation
from floe.types import MILLISECONDS_PER_YEAR


def default_range(v: Valuation) -> PnLPriceRange:
    lower = min(v.market.spot, v.strikes[0] if v.strikes else v.market.spot)
    upper = max(v.market.spot, v.strikes[-1] if v.strikes else 0.0, 1.0)
    sigma = v.reference_volatility()
    if sigma is None:
        return PnLPriceRange(min=lower * 0.8, max=upper * 1.2, points=500)
    years = 0.0 if v.earliest is None else (float(v.earliest - v.market.as_of_timestamp)) / MILLISECONDS_PER_YEAR
    width = min(0.75, max(0.05, 2.0 * sigma * math.sqrt(years)))
    return PnLPriceRange(min=lower * math.exp(-width), max=upper * math.exp(width), points=500)


def curve_grid(v: Valuation, options: PnLCurveOptions) -> PnLFloat64Array:
    if options.spots is not None and options.price_range is not None:
        raise ValueError("Choose spots or a price range")
    if options.spots is not None:
        return coordinates(options.spots, "spots", 0.0)
    return build_grid(options.price_range if options.price_range is not None else default_range(v))


def _clone_region(r: PnLRegion) -> PnLRegion:
    return PnLRegion(min=r.min, max=r.max)


def curve_writer(v: Valuation):
    exact: ExactPayoff | None = None

    def write(
        options: PnLCurveOptions,
        base: PnLFloat64Array,
        compact: tuple[PnLFloat64Array, int] | None = None,
    ) -> tuple[PnLCurveMetadata, list[PnLPoint], list[float]]:
        nonlocal exact
        slice_obj = v.compile(options)
        linear = v.horizon == "stock" or (
            v.horizon == "expiration" and slice_obj.metadata.evaluation_timestamp == v.earliest
        )
        min_val = base[0]
        max_val = base[-1]
        anchors = [v.market.spot, *v.strikes]

        meta = PnLCurveMetadata(
            scenario=slice_obj.metadata,
            current_spot=v.market.spot,
            total_entry_cost=v.total_entry_cost,
            pnl_at_current_spot=slice_obj.pnl(v.market.spot),
            price_range=PnLPriceRange(min=min_val, max=max_val, points=len(base)),
        )

        include_stats = options.include_statistics is not False
        include_be = options.include_break_evens is not False

        if v.horizon != "frontExpiration" and (include_stats or (linear and include_be)):
            if exact is None:
                exact = expiration_payoff(v.legs, v.fees)

        if include_stats:
            if exact is not None:
                s = exact.statistics
                meta.expiration_statistics = PnLExpirationStatistics(
                    max_profit=PnLBound(kind=s.max_profit.kind, amount=s.max_profit.amount),
                    max_loss=PnLBound(kind=s.max_loss.kind, amount=s.max_loss.amount),
                    max_profit_regions=[_clone_region(r) for r in s.max_profit_regions],
                    max_loss_regions=[_clone_region(r) for r in s.max_loss_regions],
                )
            else:
                meta.expiration_statistics = PnLExpirationStatistics(
                    max_profit=PnLBound(kind="unavailable"),
                    max_loss=PnLBound(kind="unavailable"),
                    max_profit_regions=[],
                    max_loss_regions=[],
                )

        if include_be:
            if linear:
                assert exact is not None
                roots = exact.roots
            else:
                search_max = max_val + max(1.0, max_val * 0.2) if max_val == min_val else max_val
                roots = numerical_roots(slice_obj.pnl, min_val, search_max, anchors, options.root_search)
            meta.break_evens = PnLBreakEvens(
                prices=list(roots.prices),
                ranges=[_clone_region(r) for r in roots.ranges],
                domain=_clone_region(roots.domain),
                method=roots.method,
                complete=roots.complete,
                converged=roots.converged,
            )
            anchors.extend(roots.prices)
            for r in roots.ranges:
                anchors.append(r.min)
                if r.max is not None:
                    anchors.append(r.max)

        significant_spots = sorted_unique(x for x in anchors if min_val <= x <= max_val)
        spots: list[float] | PnLFloat64Array = (
            base if compact is not None else sorted_unique([*base, *significant_spots])
        )
        meta.price_range = PnLPriceRange(min=min_val, max=max_val, points=len(spots))

        points: list[PnLPoint] = []
        stats: PnLSampledStatistics | None = None

        expiry_slice = (
            v.compile(
                PnLScenario(
                    spot=options.spot,
                    evaluation_timestamp=v.earliest,
                    volatility_shift=options.volatility_shift,
                    volatility_model=options.volatility_model,
                    volatility_resolver=options.volatility_resolver,
                )
            )
            if (
                options.include_expiration_curve
                and v.earliest is not None
                and v.earliest != slice_obj.metadata.evaluation_timestamp
            )
            else slice_obj
        )

        details = bool(
            compact is None
            or options.include_greeks
            or options.include_leg_breakdown
            or options.include_expiration_curve
        )

        compact_buf = compact[0] if compact is not None else None
        compact_off = compact[1] if compact is not None else 0

        for i, spot in enumerate(spots):
            if details:
                pt = slice_obj.point(spot, options)
                pnl_val = pt.pnl
                if options.include_expiration_curve:
                    pt.expiration_pnl = pnl_val if expiry_slice is slice_obj else expiry_slice.pnl(spot)
                points.append(pt)
            else:
                pnl_val = slice_obj.pnl(spot)

            if compact_buf is not None:
                compact_buf[compact_off + i] = pnl_val

            if include_stats:
                if stats is None:
                    stats = PnLSampledStatistics(
                        min_pnl=pnl_val,
                        max_pnl=pnl_val,
                        min_pnl_spot=spot,
                        max_pnl_spot=spot,
                    )
                else:
                    if pnl_val < stats.min_pnl:
                        stats.min_pnl = pnl_val
                        stats.min_pnl_spot = spot
                    if pnl_val > stats.max_pnl:
                        stats.max_pnl = pnl_val
                        stats.max_pnl_spot = spot

        if stats is not None:
            meta.sampled_statistics = stats
        return meta, points, significant_spots

    return write
