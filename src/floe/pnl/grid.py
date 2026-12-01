"""Coordinate validation and uniform grid construction for P&L evaluation."""

from __future__ import annotations

import math
import sys
from array import array
from collections.abc import Iterable, Sequence

from floe.pnl.types import PnLFloat64Array, PnLPriceRange

MIN_POSITIVE_FLOAT = sys.float_info.min * sys.float_info.epsilon  # 5e-324 (subnormal min)


def is_real(value: object) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def finite(value: object, name: str, minimum: float = -math.inf) -> float:
    if not is_real(value) or not math.isfinite(value) or value < minimum:  # type: ignore[arg-type,operator]
        raise ValueError(f"Invalid {name}")
    val = float(value)  # type: ignore[arg-type]
    return 0.0 if val == 0.0 else val


def check_count(value: object, name: str, minimum: int = 1) -> int:
    if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
        raise ValueError(f"Invalid {name}")
    return value


def coordinates(
    values: Sequence[float] | PnLFloat64Array,
    name: str,
    minimum: float = -math.inf,
) -> PnLFloat64Array:
    try:
        n = len(values)
    except TypeError as exc:
        raise ValueError(f"Invalid {name}") from exc
    check_count(n, name, 1)
    out = array("d", [0.0]) * n
    prev = -math.inf
    for i, raw in enumerate(values):
        v = finite(raw, name, minimum)
        if i > 0 and v <= prev:
            raise ValueError(f"{name} must increase strictly")
        out[i] = v
        prev = v
    return out


def build_grid(price_range: PnLPriceRange) -> PnLFloat64Array:
    min_val = finite(price_range.min, "range minimum", 0.0)
    max_val = finite(price_range.max, "range maximum", 0.0)
    points = check_count(price_range.points, "grid points", 2)
    if max_val <= min_val:
        raise ValueError("Expected min < max")
    denom = float(points - 1)
    span = max_val - min_val
    out = array("d", (max_val if i == points - 1 else min_val + span * (i / denom) for i in range(points)))
    return out


def sorted_unique(values: Iterable[float]) -> list[float]:
    normalized = {0.0 if v == 0.0 else float(v) for v in values}
    return sorted(normalized)
