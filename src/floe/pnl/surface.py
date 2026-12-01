"""2D rectangular scenario surface evaluation."""

from __future__ import annotations

import math
from array import array

from floe.pnl.grid import coordinates, finite
from floe.pnl.types import (
    PnLScenario,
    PnLScenarioAxis,
    PnLSurfaceAxis,
    PnLSurfaceOptions,
    PnLSurfaceResult,
)
from floe.pnl.valuation import Valuation


def _parse_axis(axis: PnLScenarioAxis | None) -> PnLSurfaceAxis:
    if axis is None or axis.dimension not in ("spot", "time", "volatilityShift"):
        raise ValueError("Invalid axis dimension")
    minimum = 0.0 if axis.dimension == "spot" else -math.inf
    return PnLSurfaceAxis(
        dimension=axis.dimension,
        values=coordinates(axis.values, axis.dimension, minimum),
    )


def compute_surface(v: Valuation, options: PnLSurfaceOptions) -> PnLSurfaceResult:
    x = _parse_axis(options.x)
    y = _parse_axis(options.y)
    if x.dimension == y.dimension:
        raise ValueError("Duplicate surface dimensions")

    fixed_spot = finite(options.spot if options.spot is not None else v.market.spot, "spot", 0.0)
    width = len(x.values)
    height = len(y.values)
    pnl_buf = array("d", [0.0]) * (width * height)
    min_pnl = math.inf
    max_pnl = -math.inf

    transpose = y.dimension == "spot"
    outer, inner = (x, y) if transpose else (y, x)

    meta_eval = (
        x.values[0]
        if x.dimension == "time"
        else (y.values[0] if y.dimension == "time" else options.evaluation_timestamp)
    )
    meta_shift = (
        x.values[0]
        if x.dimension == "volatilityShift"
        else (y.values[0] if y.dimension == "volatilityShift" else options.volatility_shift)
    )
    metadata = v.compile(
        PnLScenario(
            spot=options.spot,
            evaluation_timestamp=meta_eval,
            volatility_shift=meta_shift,
            volatility_model=options.volatility_model,
            volatility_resolver=options.volatility_resolver,
        )
    ).metadata

    scenario = PnLScenario(
        spot=options.spot,
        evaluation_timestamp=options.evaluation_timestamp,
        volatility_shift=options.volatility_shift,
        volatility_model=options.volatility_model,
        volatility_resolver=options.volatility_resolver,
    )

    def set_dim(dim: str, val: float) -> None:
        if dim == "time":
            scenario.evaluation_timestamp = val
        elif dim == "volatilityShift":
            scenario.volatility_shift = val
        else:
            scenario.spot = val

    for i, outer_val in enumerate(outer.values):
        set_dim(outer.dimension, outer_val)
        slice_obj = v.compile(scenario) if inner.dimension == "spot" else None
        for j, inner_val in enumerate(inner.values):
            if slice_obj is not None:
                val = slice_obj.pnl(inner_val)
            else:
                set_dim(inner.dimension, inner_val)
                val = v.compile(scenario).pnl(fixed_spot)
            idx = j * width + i if transpose else i * width + j
            pnl_buf[idx] = val
            if val < min_pnl:
                min_pnl = val
            if val > max_pnl:
                max_pnl = val

    return PnLSurfaceResult(
        x=x,
        y=y,
        width=width,
        height=height,
        pnl=pnl_buf,
        min_pnl=min_pnl,
        max_pnl=max_pnl,
        scenario=metadata,
        fixed_spot=fixed_spot,
    )
