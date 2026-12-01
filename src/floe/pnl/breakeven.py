"""Adaptive numerical break-even root search."""

from __future__ import annotations

from collections.abc import Callable, Sequence

from floe.pnl.grid import MIN_POSITIVE_FLOAT, build_grid, check_count, finite, sorted_unique
from floe.pnl.types import PnLBreakEvens, PnLPriceRange, PnLRegion, PnLRootSearch


def _sign(x: float) -> int:
    if x > 0.0:
        return 1
    if x < 0.0:
        return -1
    return 0


def numerical_roots(
    value: Callable[[float], float],
    min_val: float,
    max_val: float,
    anchors: Sequence[float],
    options: PnLRootSearch | None = None,
) -> PnLBreakEvens:
    """Refine sign changes and local extrema independently of chart resolution."""
    if options is not None:
        if options.min is not None:
            min_val = options.min
        if options.max is not None:
            max_val = options.max
        samples_raw = options.samples if options.samples is not None else 129
        xtol_raw = options.spot_tolerance if options.spot_tolerance is not None else 1e-8
        ytol_raw = options.pnl_tolerance if options.pnl_tolerance is not None else 1e-7
    else:
        samples_raw = 129
        xtol_raw = 1e-8
        ytol_raw = 1e-7

    samples = check_count(samples_raw, "root samples", 3)
    xtol = finite(xtol_raw, "spot tolerance", MIN_POSITIVE_FLOAT)
    ytol = finite(ytol_raw, "P&L tolerance", MIN_POSITIVE_FLOAT)

    xs = sorted_unique([
        *build_grid(PnLPriceRange(min=min_val, max=max_val, points=samples)),
        *(s for s in anchors if min_val <= s <= max_val),
    ])
    ys = [value(x) for x in xs]
    converged = True
    found: list[float] = []

    def bracket(a: float, b: float, fa: float, fb: float) -> None:
        nonlocal converged
        if fa == 0.0 or fb == 0.0 or _sign(fa) == _sign(fb):
            return
        for _ in range(100):
            mid = a + (b - a) / 2.0
            if mid == a or mid == b:
                break
            fm = value(mid)
            if fm == 0.0:
                found.append(mid)
                return
            if _sign(fa) == _sign(fm):
                a, fa = mid, fm
            else:
                b, fb = mid, fm
            if b - a <= xtol and min(abs(fa), abs(fb)) <= ytol:
                break
        if min(abs(fa), abs(fb)) <= ytol:
            found.append(a if abs(fa) < abs(fb) else b)
        else:
            converged = False

    n = len(xs)
    for i in range(n):
        prev_nonzero = i == 0 or ys[i - 1] != 0.0
        next_nonzero = i == n - 1 or ys[i + 1] != 0.0
        if ys[i] == 0.0 and prev_nonzero and next_nonzero:
            found.append(xs[i])
        if i > 0:
            bracket(xs[i - 1], xs[i], ys[i - 1], ys[i])
        if i == 0 or i == n - 1:
            continue
        left = ys[i] - ys[i - 1]
        right = ys[i + 1] - ys[i]
        if not (left * right < 0.0):
            continue
        sign = 1.0 if left < 0.0 else -1.0
        a, b = xs[i - 1], xs[i + 1]
        for _ in range(100):
            if b - a <= xtol:
                break
            u = a + (b - a) / 3.0
            v = b - (b - a) / 3.0
            if sign * value(u) <= sign * value(v):
                b = v
            else:
                a = u
        x = (a + b) / 2.0
        y = value(x)
        if abs(y) <= ytol:
            found.append(x)
        else:
            bracket(xs[i - 1], x, ys[i - 1], y)
            bracket(x, xs[i + 1], y, ys[i + 1])

    deduped = sorted_unique(found)
    prices: list[float] = []
    for x in deduped:
        if not prices or x - prices[-1] > 4.0 * xtol:
            prices.append(x)

    return PnLBreakEvens(
        prices=prices,
        ranges=[],
        domain=PnLRegion(min=min_val, max=float(max_val)),
        method="numerical",
        complete=False,
        converged=converged,
    )
