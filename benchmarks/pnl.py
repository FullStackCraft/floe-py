"""Informational CPU and memory benchmarks for the floe-py P&L engine.

Uses Python standard-library `time.perf_counter`, `timeit`, and `tracemalloc`
without external dependencies. Run with:
    PYTHONPATH=src python benchmarks/pnl.py
"""

from __future__ import annotations

from array import array
import datetime as dt
import os
import platform
import time
import timeit
import tracemalloc

from floe import (
    BlackScholesParams,
    PnLBatchItem,
    PnLBatchOptions,
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLPriceRange,
    PnLScenarioAxis,
    PnLSurfaceOptions,
    PnLVolatilityModel,
    black_scholes,
    calculate_greeks,
    calculate_pnl_curve,
    calculate_pnl_curves,
    prepare_pnl_position,
)

WARMUP = 3
RUNS = 15

NOW = int(dt.datetime(2026, 1, 2, tzinfo=dt.timezone.utc).timestamp() * 1000)
EXPIRY = NOW + 7 * 86_400_000
MARKET = PnLMarketContext(as_of_timestamp=NOW, spot=100.0, risk_free_rate=0.04)


def _opt(strike: float, quantity: float) -> PnLOptionLeg:
    return PnLOptionLeg(
        option_type="call",
        quantity=quantity,
        strike=strike,
        expiration_timestamp=EXPIRY,
        entry_price=3.0,
        implied_volatility=0.25,
    )


SINGLE = PnLPosition(legs=[_opt(100, 1)])
FOUR = PnLPosition(legs=[_opt(90, 1), _opt(95, -1), _opt(105, -1), _opt(110, 1)])


def _coords(lo: float, hi: float, n: int) -> array:
    return array("d", (lo + (hi - lo) * i / (n - 1) for i in range(n)))


def _quantile(xs: list[float], q: float) -> float:
    s = sorted(xs)
    idx = max(0, int(len(s) * q + 0.999999) - 1)
    return s[idx]


def main() -> None:
    rows: list[dict[str, object]] = []
    checksum = 0.0

    def bench(name: str, evaluations: int, run) -> None:
        nonlocal checksum
        for _ in range(WARMUP):
            chk, _b = run()
            checksum += chk

        times_ms: list[float] = []
        numeric_bytes = 0
        for _ in range(RUNS):
            t0 = time.perf_counter()
            chk, numeric_bytes = run()
            times_ms.append((time.perf_counter() - t0) * 1000.0)
            checksum += chk

        tracemalloc.start()
        chk, _ = run()
        _cur, peak_bytes = tracemalloc.get_traced_memory()
        tracemalloc.stop()
        checksum += chk

        median = _quantile(times_ms, 0.5)
        p95 = _quantile(times_ms, 0.95)
        rows.append(
            {
                "workload": name,
                "median_ms": round(median, 3),
                "p95_ms": round(p95, 3),
                "eval_per_sec": round((evaluations * 1000.0) / median),
                "numeric_kb": round(numeric_bytes / 1024.0, 1),
                "peak_alloc_kb": round(peak_bytes / 1024.0, 1),
            }
        )

    def batch(label: str, n: int, points: int, position: PnLPosition, expiry_only: bool = False, dynamic: bool = False) -> None:
        items = [PnLBatchItem(prepared=prepare_pnl_position(position, MARKET)) for _ in range(n)]
        opts = PnLBatchOptions(
            include_break_evens=False,
            include_statistics=False,
            price_range=PnLPriceRange(min=75, max=125, points=points),
            evaluation_timestamp=EXPIRY if expiry_only else NOW,
            volatility_model=(
                PnLVolatilityModel(kind="coupled", beta_return=-0.2, beta_abs_return=0.3)
                if dynamic
                else PnLVolatilityModel(kind="constant")
            ),
        )

        def run():
            b = calculate_pnl_curves(items, opts)
            total_bytes = b.pnl.itemsize * len(b.pnl) + sum(g.itemsize * len(g) for g in b.grids)
            return b.pnl[-1], total_bytes

        bench(label, n * (points + 1), run)

    print(
        f"Python {platform.python_version()} · {platform.system()} {platform.release()} {platform.machine()} · "
        f"{os.cpu_count()} CPUs · {WARMUP} warm-ups, median & p95 of {RUNS} runs"
    )

    batch("expiration · 100 curves × 50 · 1 leg", 100, 50, SINGLE, expiry_only=True)
    batch("expiration · 100 × 500 · 1 leg", 100, 500, SINGLE, expiry_only=True)
    batch("theoretical · 1 × 500 · 1 leg", 1, 500, SINGLE)
    batch("theoretical · 100 × 500 · 1 leg", 100, 500, SINGLE)
    batch("theoretical · 100 × 500 · 4 legs", 100, 500, FOUR)
    batch("coupled IV · 100 × 500 · 4 legs", 100, 500, FOUR, dynamic=True)

    prep_single = prepare_pnl_position(SINGLE, MARKET)
    surf_opts = PnLSurfaceOptions(
        x=PnLScenarioAxis(dimension="spot", values=_coords(75.0, 125.0, 200)),
        y=PnLScenarioAxis(dimension="time", values=_coords(float(NOW), float(EXPIRY), 100)),
    )
    bench(
        "surface · 1 × 200 × 100 spot/time",
        200 * 100,
        lambda: (prep_single.calculate_surface(surf_opts).min_pnl, (200 * 100 + 200 + 100) * 8),
    )

    bench(
        "slider · 1 prepared curve × 501, roots + stats",
        502,
        lambda: (
            prep_single.calculate_curve(PnLCurveOptions(price_range=PnLPriceRange(min=75, max=125, points=501))).points[-1].pnl,
            501 * 4 * 8,
        ),
    )

    # timeit micro-comparison for black_scholes vs calculate_greeks
    bs_params = BlackScholesParams(
        spot=100.0, strike=100.0, option_type="call", risk_free_rate=0.04, volatility=0.25, time_to_expiry=7.0 / 365.0
    )
    bs_ms = timeit.timeit(lambda: black_scholes(bs_params), number=10_000) * 1000.0
    gr_ms = timeit.timeit(lambda: calculate_greeks(bs_params).price, number=10_000) * 1000.0

    header = f"{'Workload':<48} {'Median (ms)':>11} {'p95 (ms)':>9} {'Eval/s':>11} {'Num KB':>8} {'Peak KB':>9}"
    print("\n" + header)
    print("-" * len(header))
    for r in rows:
        print(
            f"{r['workload']:<48} {r['median_ms']:>11.3f} {r['p95_ms']:>9.3f} "
            f"{r['eval_per_sec']:>11,d} {r['numeric_kb']:>8.1f} {r['peak_alloc_kb']:>9.1f}"
        )
    print(f"\ntimeit 10,000 calls: black_scholes = {bs_ms:.2f} ms · calculate_greeks = {gr_ms:.2f} ms · checksum = {checksum:.2f}")


if __name__ == "__main__":
    main()
