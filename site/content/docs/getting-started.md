---
title: Getting Started
description: Install floe and start running options analytics in Python.
order: 1
---

## Installation

Install from GitHub until the 0.1.0 PyPI release is verified:

```bash
pip install git+https://github.com/FullStackCraft/floe-py.git
```

## Quick Start

```python
from floe import BlackScholesParams, black_scholes, calculate_greeks

params = BlackScholesParams(
    spot=100.0,
    strike=105.0,
    time_to_expiry=0.25,
    risk_free_rate=0.05,
    volatility=0.20,
    dividend_yield=0.01,
    option_type="call",
)

price = black_scholes(params)
greeks = calculate_greeks(params)

print(price)
print(greeks.delta, greeks.gamma, greeks.theta)
```

## Package Layout

`floe` is organized by focused Python modules:

1. `blackscholes` for pricing, Greeks, implied volatility, and time-to-expiry helpers.
2. `volatility` for IV surfaces and smile smoothing.
3. `exposure` for canonical/state-weighted/flow-delta dealer exposures.
4. `hedgeflow` for impulse curve, charm integral, and pressure cloud analysis.
5. `impliedpdf` for risk-neutral distribution estimation and adjusted PDFs.
6. `iv` and `rv` for model-free IV vs realized volatility workflows.
7. `volresponse` for IV response z-score classification.
8. `occ`, `adapters`, and `apiclient` for symbol utilities, broker normalization, and dataset APIs.
9. `pnl` for stock and multi-leg option profit and loss curves, exact expiration bounds, break-evens, zero-copy batches, and 2D surfaces.
10. `metrics` for lognormal finishing probabilities, POP, EV, Kelly sizing, annualized returns, and Reg T / Cboe Rule 10.3 margin requirements.
11. `price` for lognormal, Gaussian, and Breeden-Litzenberger option-implied terminal price curves and expected-move intervals.

## Notes

- Time-sensitive APIs take explicit millisecond timestamps.
- `calculate_implied_volatility` returns IV in percent (`20` means `20%`).
- Most chain-based functions consume `OptionChain` and `NormalizedOption`.

## Next Steps

- Read the [API Reference](/documentation/api-reference)
- Explore [Recipes](/documentation/recipes)
- Run end-to-end patterns in [Examples](/examples)

## Calculate an Expiration Payoff

Supply entry premiums per unit, contract counts, and one reference timestamp. This illustrative AAPL trade uses a \$3 entry premium and the default 100-share multiplier:

```python
import time
from floe import (
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    calculate_pnl_curve,
)

now = int(time.time() * 1000)
expiration_timestamp = now + 7 * 86_400_000

curve = calculate_pnl_curve(
    PnLPosition(
        symbol="AAPL",
        legs=[
            PnLOptionLeg(
                option_type="call",
                strike=355.0,
                expiration_timestamp=expiration_timestamp,
                quantity=1,
                entry_price=3.0,
            )
        ],
    ),
    PnLMarketContext(spot=354.0, as_of_timestamp=now, risk_free_rate=0.04),
    PnLCurveOptions(evaluation_timestamp=expiration_timestamp),
)

print(curve.break_evens.prices)           # [358.0]
print(curve.expiration_statistics.max_loss)  # PnLBound(kind='finite', amount=300.0)
```

Explore all 18 AAPL strategies, volatility models, and static diagrams in [Profit & Loss Analysis](/examples/profit-and-loss), or inspect probabilities, Kelly sizing, and Reg T / cash margin across those same strategies in [Trade Metrics & Margin](/examples/trade-metrics-and-margin).

## Overlay a Terminal Price Curve

Reuse the payoff's `spots` coordinates so every density point aligns with strikes and curve samples:

```python
from floe import PriceCurveOptions, PriceMarketContext, calculate_price_curve

pc = calculate_price_curve(
    PriceMarketContext(spot=354.0, as_of_timestamp=now, risk_free_rate=0.04),
    PriceCurveOptions(
        evaluation_timestamp=expiration_timestamp,
        volatility=0.25,
        spots=[p.spot for p in curve.points],
    ),
)
print(pc.expected_moves.one_sigma, pc.covered_probability)
```

Compare lognormal, Gaussian, and option-implied curves overlaid on expiration P&L in [Price Curves](/examples/price-curves).
