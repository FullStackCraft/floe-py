---
title: Profit & Loss Analysis
description: Calculate expiration payoffs, theoretical P&L curves, break-even prices, volatility scenarios, zero-copy screener batches, and 2D surfaces in Python.
order: 8
---

`floe.pnl` evaluates single-leg and multi-leg stock and option strategies across underlying price, time, and implied volatility with zero external dependencies. Below are runnable Python examples using the canonical AAPL \$354.00 dataset (`2026-11-30 21:00 UTC`), followed by static payoff diagrams and native Python snippets for all 18 Option Screener strategies.

## Single-Leg Valuation Today vs Expiration

Evaluate a 7-day AAPL \$355 long call after a 3% rally (\$365) both today (with fixed-IV Greeks and leg breakdown) and at expiration (with exact break-even and global bounds):

```python
import datetime as dt
from floe import (
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    PnLScenario,
    calculate_pnl,
    prepare_pnl_position,
)

DAY_MS = 86_400_000
as_of = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
expiry = as_of + 7 * DAY_MS

market = PnLMarketContext(spot=354.0, as_of_timestamp=as_of, risk_free_rate=0.04, dividend_yield=0.004)
long_call = PnLPosition(
    id="LC",
    symbol="AAPL",
    legs=[
        PnLOptionLeg(
            option_type="call",
            strike=355.0,
            expiration_timestamp=expiry,
            quantity=1,
            implied_volatility=0.25,
            entry_price=4.5258,
        )
    ],
)

prepared = prepare_pnl_position(long_call, market)
rally = 365.0

today = calculate_pnl(long_call, market, PnLPointOptions(spot=rally, include_leg_breakdown=True, include_greeks=True))
print(f"Now at ${rally:.0f}: P&L ${today.pnl:.2f} · value ${today.position_value:.2f} · cost ${today.total_entry_cost:.2f}")
print(f"Greeks: delta={today.greeks.delta:.2f} gamma={today.greeks.gamma:.2f} theta={today.greeks.theta:.2f}/day vega={today.greeks.vega:.2f}")

at_expiry = prepared.calculate_point(PnLScenario(spot=rally, evaluation_timestamp=expiry))
curve = prepared.calculate_curve(PnLCurveOptions(evaluation_timestamp=expiry))
print(f"At expiration at ${rally:.0f}: P&L ${at_expiry.pnl:.2f}")
print(
    f"Break-even: ${curve.break_evens.prices[0]:.2f} · "
    f"Max profit: {curve.expiration_statistics.max_profit.kind} · "
    f"Max loss: ${curve.expiration_statistics.max_loss.amount:.2f}"
)
```

**Output:**

```text
Now at $365: P&L $715.77 · value $1168.35 · cost $452.58
Greeks: delta=79.94 gamma=2.22 theta=-28.06/day vega=14.17
At expiration at $365: P&L $547.42
Break-even: $359.53 · Max profit: unlimited · Max loss: $452.58
```

## Multi-Leg Iron Condor & Calendar Spread

Same-expiration strategies yield exact closed-form break-evens and risk regions (`analytic`), while multi-expiration calendars evaluate at the front expiration (`frontExpiration`) and refine roots numerically:

```python
# 7-day AAPL 335/345/365/375 Iron Condor (net entry credit -$233.37)
condor_expiry = condor.calculate_curve(PnLCurveOptions(evaluation_timestamp=condor.earliest_expiration))
print(f"Iron condor break-evens: {[round(x, 2) for x in condor_expiry.break_evens.prices]} ({condor_expiry.break_evens.method})")
print(
    f"Max profit: ${condor_expiry.expiration_statistics.max_profit.amount:.2f} · "
    f"Max loss: ${condor_expiry.expiration_statistics.max_loss.amount:.2f}"
)

# 7d / 30d AAPL 355 Long Call Calendar (net entry debit $642.34)
cal_front = calendar.calculate_curve(PnLCurveOptions(evaluation_timestamp=calendar.earliest_expiration))
print(
    f"Calendar front break-evens: {[round(x, 2) for x in cal_front.break_evens.prices]} "
    f"({cal_front.break_evens.method}, complete={cal_front.break_evens.complete})"
)
```

**Output:**

```text
Iron condor break-evens: [342.67, 367.33] (analytic)
Max profit: $233.37 · Max loss: $766.63
Calendar front break-evens: [347.29, 363.88] (numerical, complete=False)
```

## Batch Screening — 100 Strategy Curves

`calculate_pnl_curves` packs every row into a single contiguous `array('d')` buffer (`memoryview`-compatible and zero-copy for downstream NumPy research):

```python
import time
from floe import PnLBatchItem, PnLBatchOptions, PnLPriceRange, calculate_pnl_curves

price_range = PnLPriceRange(min=301.0, max=407.0, points=50)
t0 = time.perf_counter()
batch = calculate_pnl_curves(
    items,
    PnLBatchOptions(price_range=price_range, include_break_evens=False, include_statistics=False),
)
elapsed_ms = (time.perf_counter() - t0) * 1000.0

print(
    f"{len(batch.rows)} rows · {len(batch.pnl)} values in one "
    f"{batch.pnl.itemsize * len(batch.pnl):,} byte array('d') ({elapsed_ms:.2f} ms) · "
    f"{len(batch.grids)} shared grid"
)
```

To score those same 18 AAPL strategies by probability of profit, expected value, Kelly fraction, annualized return on margin, and Cboe Rule 10.3 / Regulation T margin requirements, see [Trade Metrics & Margin](/examples/trade-metrics-and-margin).
