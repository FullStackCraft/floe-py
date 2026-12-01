"""Profit and loss scenario engine for stock and multi-leg options strategies."""

from __future__ import annotations

import math
import weakref
from array import array
from collections.abc import Sequence
from dataclasses import dataclass

from floe.pnl.curve import curve_grid, curve_writer, default_range
from floe.pnl.grid import MIN_POSITIVE_FLOAT, build_grid, coordinates, finite
from floe.pnl.surface import compute_surface
from floe.pnl.types import (
    PnLBatchErrorMode,
    PnLBatchFailure,
    PnLBatchOptions,
    PnLBatchRow,
    PnLBound,
    PnLBoundKind,
    PnLBreakEvenMethod,
    PnLBreakEvens,
    PnLCurveBatch,
    PnLCurveMetadata,
    PnLCurveOptions,
    PnLCurveResult,
    PnLEnvelopeResult,
    PnLExpirationStatistics,
    PnLFloat64Array,
    PnLGreeks,
    PnLHorizon,
    PnLLeg,
    PnLLegResult,
    PnLMarketContext,
    PnLOptionLeg,
    PnLOutputOptions,
    PnLPoint,
    PnLPointOptions,
    PnLPointResult,
    PnLPosition,
    PnLPriceRange,
    PnLRegion,
    PnLRootSearch,
    PnLSampledStatistics,
    PnLScenario,
    PnLScenarioAxis,
    PnLScenarioDimension,
    PnLScenarioMetadata,
    PnLScenarioSensitivities,
    PnLSmileResult,
    PnLStockLeg,
    PnLSurfaceAxis,
    PnLSurfaceOptions,
    PnLSurfaceResult,
    PnLVolatilityContext,
    PnLVolatilityModel,
    PnLVolatilityModelKind,
    PnLVolatilityResolver,
)
from floe.pnl.valuation import Valuation


class _EngineState:
    __slots__ = ("valuation", "write")

    def __init__(self, position: PnLPosition, market: PnLMarketContext) -> None:
        self.valuation = Valuation(position, market)
        self.write = curve_writer(self.valuation)


_ENGINES: weakref.WeakKeyDictionary[PreparedPnLPosition, _EngineState] = weakref.WeakKeyDictionary()


def _to_point_options(options: PnLPointOptions | PnLScenario | None) -> PnLPointOptions:
    if options is None:
        return PnLPointOptions()
    if isinstance(options, PnLPointOptions):
        return options
    return PnLPointOptions(
        spot=options.spot,
        evaluation_timestamp=options.evaluation_timestamp,
        volatility_shift=options.volatility_shift,
        volatility_model=options.volatility_model,
        volatility_resolver=options.volatility_resolver,
    )


def _merge_scenario(base: PnLScenario, override: PnLScenario) -> PnLScenario:
    return PnLScenario(
        spot=override.spot if override.spot is not None else base.spot,
        evaluation_timestamp=(
            override.evaluation_timestamp
            if override.evaluation_timestamp is not None
            else base.evaluation_timestamp
        ),
        volatility_shift=(
            override.volatility_shift if override.volatility_shift is not None else base.volatility_shift
        ),
        volatility_model=(
            override.volatility_model if override.volatility_model is not None else base.volatility_model
        ),
        volatility_resolver=(
            override.volatility_resolver
            if override.volatility_resolver is not None
            else base.volatility_resolver
        ),
    )


def _merge_curve_options(shared: PnLCurveOptions, own: PnLCurveOptions | None) -> PnLCurveOptions:
    if own is None:
        return PnLCurveOptions(
            spot=shared.spot,
            evaluation_timestamp=shared.evaluation_timestamp,
            volatility_shift=shared.volatility_shift,
            volatility_model=shared.volatility_model,
            volatility_resolver=shared.volatility_resolver,
            include_expiration_curve=shared.include_expiration_curve,
            include_leg_breakdown=shared.include_leg_breakdown,
            include_greeks=shared.include_greeks,
            include_break_evens=shared.include_break_evens,
            include_statistics=shared.include_statistics,
            price_range=shared.price_range,
            spots=shared.spots,
            root_search=shared.root_search,
        )
    scen = _merge_scenario(shared, own)
    price_range = own.price_range if own.price_range is not None else shared.price_range
    spots = own.spots if own.spots is not None else shared.spots
    if own.spots is not None and own.price_range is None:
        price_range = None
    if own.price_range is not None and own.spots is None:
        spots = None

    return PnLCurveOptions(
        spot=scen.spot,
        evaluation_timestamp=scen.evaluation_timestamp,
        volatility_shift=scen.volatility_shift,
        volatility_model=scen.volatility_model,
        volatility_resolver=scen.volatility_resolver,
        include_expiration_curve=(
            own.include_expiration_curve
            if own.include_expiration_curve is not None
            else shared.include_expiration_curve
        ),
        include_leg_breakdown=(
            own.include_leg_breakdown
            if own.include_leg_breakdown is not None
            else shared.include_leg_breakdown
        ),
        include_greeks=own.include_greeks if own.include_greeks is not None else shared.include_greeks,
        include_break_evens=(
            own.include_break_evens if own.include_break_evens is not None else shared.include_break_evens
        ),
        include_statistics=(
            own.include_statistics if own.include_statistics is not None else shared.include_statistics
        ),
        price_range=price_range,
        spots=spots,
        root_search=own.root_search if own.root_search is not None else shared.root_search,
    )


class PreparedPnLPosition:
    """Reusable snapshot of a strategy and market context for fast scenario valuation."""

    def __init__(self, state: _EngineState) -> None:
        self._earliest = state.valuation.earliest
        self._total_entry_cost = state.valuation.total_entry_cost
        _ENGINES[self] = state

    @property
    def earliest_expiration(self) -> int | None:
        return self._earliest

    @property
    def total_entry_cost(self) -> float:
        return self._total_entry_cost

    def calculate_point(self, options: PnLPointOptions | PnLScenario | None = None) -> PnLPointResult:
        state = _ENGINES[self]
        v = state.valuation
        opts = _to_point_options(options)
        spot = finite(opts.spot if opts.spot is not None else v.market.spot, "spot", 0.0)
        slice_obj = v.compile(opts)
        pt = slice_obj.point(spot, opts)
        if opts.include_expiration_curve:
            pt.expiration_pnl = (
                pt.pnl
                if v.earliest is None or v.earliest == slice_obj.metadata.evaluation_timestamp
                else v.compile(
                    PnLScenario(
                        spot=opts.spot,
                        evaluation_timestamp=v.earliest,
                        volatility_shift=opts.volatility_shift,
                        volatility_model=opts.volatility_model,
                        volatility_resolver=opts.volatility_resolver,
                    )
                ).pnl(spot)
            )
        return PnLPointResult(
            spot=pt.spot,
            position_value=pt.position_value,
            pnl=pt.pnl,
            total_entry_cost=pt.total_entry_cost,
            expiration_pnl=pt.expiration_pnl,
            legs=pt.legs,
            greeks=pt.greeks,
            scenario_sensitivities=pt.scenario_sensitivities,
            scenario=slice_obj.metadata,
        )

    def calculate_curve(self, options: PnLCurveOptions | None = None) -> PnLCurveResult:
        state = _ENGINES[self]
        opts = options if options is not None else PnLCurveOptions()
        meta, points, _sig = state.write(opts, curve_grid(state.valuation, opts))
        return PnLCurveResult(
            scenario=meta.scenario,
            current_spot=meta.current_spot,
            pnl_at_current_spot=meta.pnl_at_current_spot,
            total_entry_cost=meta.total_entry_cost,
            price_range=meta.price_range,
            break_evens=meta.break_evens,
            expiration_statistics=meta.expiration_statistics,
            sampled_statistics=meta.sampled_statistics,
            points=points,
        )

    def calculate_surface(self, options: PnLSurfaceOptions) -> PnLSurfaceResult:
        state = _ENGINES[self]
        return compute_surface(state.valuation, options)

    def resolve_smile(
        self,
        leg_index: int,
        strikes: Sequence[float] | PnLFloat64Array,
        scenario: PnLScenario | None = None,
    ) -> PnLSmileResult:
        state = _ENGINES[self]
        return state.valuation.resolve_smile(
            leg_index,
            coordinates(strikes, "smile strikes", MIN_POSITIVE_FLOAT),
            scenario,
        )

    def calculate_envelope(
        self,
        options: PnLCurveOptions | None,
        scenarios: Sequence[PnLScenario],
    ) -> PnLEnvelopeResult:
        if not scenarios:
            raise ValueError("Envelope requires scenarios")
        state = _ENGINES[self]
        v = state.valuation
        opts = options if options is not None else PnLCurveOptions()
        spots = curve_grid(v, opts)
        n = len(spots)
        min_pnl = array("d", [math.inf]) * n
        max_pnl = array("d", [-math.inf]) * n
        for stress in scenarios:
            slice_obj = v.compile(_merge_scenario(opts, stress))
            for i in range(n):
                val = slice_obj.pnl(spots[i])
                if val < min_pnl[i]:
                    min_pnl[i] = val
                if val > max_pnl[i]:
                    max_pnl[i] = val
        return PnLEnvelopeResult(spots=spots, min_pnl=min_pnl, max_pnl=max_pnl)


@dataclass
class PnLBatchItem:
    """One row input to `calculate_pnl_curves` via either `(position, market)` or `prepared`."""

    position: PnLPosition | None = None
    market: PnLMarketContext | None = None
    prepared: PreparedPnLPosition | None = None
    options: PnLCurveOptions | None = None


def prepare_pnl_position(position: PnLPosition, market: PnLMarketContext) -> PreparedPnLPosition:
    """Snapshot a strategy and its market data for repeated synchronous valuations."""
    return PreparedPnLPosition(_EngineState(position, market))


def calculate_pnl(
    position: PnLPosition,
    market: PnLMarketContext,
    scenario: PnLPointOptions | PnLScenario | None = None,
) -> PnLPointResult:
    """Evaluate one hypothetical state against the supplied entry prices."""
    return prepare_pnl_position(position, market).calculate_point(scenario)


def calculate_pnl_curve(
    position: PnLPosition,
    market: PnLMarketContext,
    options: PnLCurveOptions | None = None,
) -> PnLCurveResult:
    """Evaluate a spot slice and optionally calculate roots and statistics."""
    return prepare_pnl_position(position, market).calculate_curve(options)


def calculate_pnl_surface(
    position: PnLPosition,
    market: PnLMarketContext,
    options: PnLSurfaceOptions,
) -> PnLSurfaceResult:
    """Evaluate a rectangular slice across two distinct dimensions in row-major order."""
    return prepare_pnl_position(position, market).calculate_surface(options)


def calculate_pnl_curves(
    items: Sequence[PnLBatchItem],
    defaults: PnLBatchOptions | PnLCurveOptions | None = None,
) -> PnLCurveBatch:
    """Calculate many independent curves into one packed float64 `array('d')` buffer."""
    on_error: PnLBatchErrorMode = "throw"
    if defaults is None:
        shared = PnLCurveOptions()
    elif isinstance(defaults, PnLBatchOptions):
        on_error = defaults.on_error
        shared = defaults
    else:
        shared = defaults

    if on_error not in ("throw", "collect"):
        raise ValueError("Invalid batch error mode")

    grids: list[PnLFloat64Array] = []
    range_indices: dict[tuple[float, float, int], int] = {}
    spot_id_indices: dict[int, int] = {}
    candidates: dict[tuple[int, float, float], list[int]] = {}

    def intern(coords: PnLFloat64Array) -> int:
        key = (len(coords), coords[0], coords[-1])
        group = candidates.setdefault(key, [])
        for idx in group:
            if grids[idx] == coords:
                return idx
        idx = len(grids)
        grids.append(coords)
        group.append(idx)
        return idx

    def grid_for(opts: PnLCurveOptions, v: Valuation | None = None) -> int:
        if v is None and opts.spots is None and opts.price_range is None:
            return -1
        if opts.spots is not None:
            obj_id = id(opts.spots)
            if obj_id in spot_id_indices:
                return spot_id_indices[obj_id]
            idx = intern(coordinates(opts.spots, "spots", 0.0))
            spot_id_indices[obj_id] = idx
            return idx
        r = opts.price_range if opts.price_range is not None else default_range(v)  # type: ignore[arg-type]
        r_key = (r.min, r.max, r.points)
        if r_key not in range_indices:
            range_indices[r_key] = intern(build_grid(r))
        return range_indices[r_key]

    def fmt_err(i: int, exc: BaseException | str) -> str:
        return f"Batch row {i}: {exc}"

    size = 0
    plan: list[tuple[int, str | None, _EngineState | None, PnLCurveOptions, int, int, int, str | None]] = []

    for index, item in enumerate(items):
        valid = isinstance(item, PnLBatchItem)
        own = item.options if valid else None
        opts = _merge_curve_options(shared, own)
        position_id = item.position.id if (valid and item.position is not None) else None
        state: _EngineState | None = None
        grid_idx = -1

        try:
            if not valid:
                raise TypeError("Expected a batch item")
            if item.prepared is not None:
                state = _ENGINES.get(item.prepared)
                if state is None:
                    raise TypeError("Expected a prepared FLOE position")
            elif item.position is not None and item.market is not None:
                state = _EngineState(item.position, item.market)
            else:
                raise TypeError("Expected a batch item")

            position_id = state.valuation.id
            if opts.spots is not None and opts.price_range is not None:
                raise ValueError("Choose spots or a price range")
            grid_idx = grid_for(opts, state.valuation)
        except Exception as exc:
            try:
                grid_idx = -1 if (opts.spots is not None and opts.price_range is not None) else grid_for(opts, None)
            except Exception:
                grid_idx = -1
            length = 0 if grid_idx < 0 else len(grids[grid_idx])
            offset = size
            size += length
            plan.append((index, position_id, None, opts, offset, length, grid_idx, fmt_err(index, exc)))
            continue

        offset = size
        length = len(grids[grid_idx])
        size += length
        plan.append((index, position_id, state, opts, offset, length, grid_idx, None))

    pnl_buf = array("d", [0.0]) * size
    rows: list[PnLBatchRow | PnLBatchFailure] = []

    def make_failure(idx: int, pos_id: str | None, offset: int, length: int, g_idx: int, error: str) -> PnLBatchFailure:
        for k in range(offset, offset + length):
            pnl_buf[k] = math.nan
        return PnLBatchFailure(
            index=idx,
            position_id=pos_id,
            offset=offset,
            length=length,
            grid_index=g_idx,
            error=error,
        )

    for idx, pos_id, state, opts, offset, length, g_idx, err_msg in plan:
        if err_msg is not None or state is None:
            err = err_msg if err_msg is not None else fmt_err(idx, "not evaluated")
            if on_error == "throw":
                raise ValueError(err)
            rows.append(make_failure(idx, pos_id, offset, length, g_idx, err))
            continue

        try:
            meta, pts, sig_spots = state.write(opts, grids[g_idx], (pnl_buf, offset))
            rows.append(
                PnLBatchRow(
                    scenario=meta.scenario,
                    current_spot=meta.current_spot,
                    pnl_at_current_spot=meta.pnl_at_current_spot,
                    total_entry_cost=meta.total_entry_cost,
                    price_range=meta.price_range,
                    break_evens=meta.break_evens,
                    expiration_statistics=meta.expiration_statistics,
                    sampled_statistics=meta.sampled_statistics,
                    index=idx,
                    offset=offset,
                    length=length,
                    grid_index=g_idx,
                    significant_spots=sig_spots,
                    points=pts if pts else None,
                )
            )
        except Exception as exc:
            err = fmt_err(idx, exc)
            if on_error == "throw":
                raise ValueError(err) from exc
            rows.append(make_failure(idx, pos_id, offset, length, g_idx, err))

    lengths = {p[5] for p in plan}
    return PnLCurveBatch(
        grids=grids,
        pnl=pnl_buf,
        rows=rows,
        position_ids=[p[1] for p in plan],
        points_per_curve=plan[0][5] if (len(lengths) == 1 and len(plan) > 0) else None,
    )


__all__ = [
    "PnLBatchErrorMode",
    "PnLBatchFailure",
    "PnLBatchItem",
    "PnLBatchOptions",
    "PnLBatchRow",
    "PnLBound",
    "PnLBoundKind",
    "PnLBreakEvenMethod",
    "PnLBreakEvens",
    "PnLCurveBatch",
    "PnLCurveMetadata",
    "PnLCurveOptions",
    "PnLCurveResult",
    "PnLEnvelopeResult",
    "PnLExpirationStatistics",
    "PnLFloat64Array",
    "PnLGreeks",
    "PnLHorizon",
    "PnLLeg",
    "PnLLegResult",
    "PnLMarketContext",
    "PnLOptionLeg",
    "PnLOutputOptions",
    "PnLPoint",
    "PnLPointOptions",
    "PnLPointResult",
    "PnLPosition",
    "PnLPriceRange",
    "PnLRegion",
    "PnLRootSearch",
    "PnLSampledStatistics",
    "PnLScenario",
    "PnLScenarioAxis",
    "PnLScenarioDimension",
    "PnLScenarioMetadata",
    "PnLScenarioSensitivities",
    "PnLSmileResult",
    "PnLStockLeg",
    "PnLSurfaceAxis",
    "PnLSurfaceOptions",
    "PnLSurfaceResult",
    "PnLVolatilityContext",
    "PnLVolatilityModel",
    "PnLVolatilityModelKind",
    "PnLVolatilityResolver",
    "PreparedPnLPosition",
    "calculate_pnl",
    "calculate_pnl_curve",
    "calculate_pnl_curves",
    "calculate_pnl_surface",
    "prepare_pnl_position",
]
