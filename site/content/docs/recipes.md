---
title: Recipes
description: Practical Python workflows combining floe modules.
order: 3
---

## Build IV Surfaces and Dealer Exposures

```python
import time

from floe import (
    ExposureCalculationOptions,
    OptionChain,
    calculate_gamma_vanna_charm_exposures,
    get_iv_surfaces,
)

now = int(time.time() * 1000)

chain = OptionChain(
    symbol="SPY",
    spot=450.5,
    risk_free_rate=0.05,
    dividend_yield=0.01,
    options=load_options(),
)

surfaces = get_iv_surfaces("totalvariance", chain, now)
variants = calculate_gamma_vanna_charm_exposures(
    chain,
    surfaces,
    ExposureCalculationOptions(as_of_timestamp=now),
)

for exp in variants:
    print(exp.expiration, exp.canonical.total_net_exposure, exp.canonical.strike_of_max_gamma)


def load_options():
    return []
```

## Use Market Price -> IV -> Greeks

```python
import time

from floe import (
    BlackScholesParams,
    calculate_greeks,
    calculate_implied_volatility,
    get_time_to_expiration_in_years,
)

now = int(time.time() * 1000)
expiry = now + 30 * 24 * 60 * 60 * 1000

tte = get_time_to_expiration_in_years(expiry, now)

iv_percent = calculate_implied_volatility(
    2.50,  # market option price
    100.0,
    105.0,
    0.05,
    0.01,
    tte,
    "call",
)

greeks = calculate_greeks(
    BlackScholesParams(
        spot=100,
        strike=105,
        time_to_expiry=tte,
        risk_free_rate=0.05,
        dividend_yield=0.01,
        volatility=iv_percent / 100.0,
        option_type="call",
    )
)

print(iv_percent)
print(greeks.price, greeks.delta, greeks.vega)
```

## Run Combined Hedge Flow Analysis

```python
from floe import CharmIntegralConfig, HedgeImpulseConfig, analyze_hedge_flow

analysis = analyze_hedge_flow(
    canonical_exposure,
    call_surface,
    HedgeImpulseConfig(),
    CharmIntegralConfig(),
    now_ms,
)

print(analysis.impulse_curve.regime)
print(analysis.charm_integral.direction)
print(analysis.regime_params.regime)
```

## Price an AAPL Calendar at Its Front Expiration

The short call expires in seven days while the long call still has 23 days of time value remaining. `prepare_pnl_position` prices both legs at the front expiration and computes deterministic volatility stress envelopes:

```python
import time
from floe import (
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLScenario,
    prepare_pnl_position,
)

now = int(time.time() * 1000)
day = 86_400_000
market = PnLMarketContext(as_of_timestamp=now, spot=354.0, risk_free_rate=0.04)

spread = prepare_pnl_position(
    PnLPosition(
        symbol="AAPL",
        legs=[
            PnLOptionLeg(
                option_type="call",
                strike=355.0,
                implied_volatility=0.25,
                quantity=-1,
                entry_price=4.0,
                expiration_timestamp=now + 7 * day,
            ),
            PnLOptionLeg(
                option_type="call",
                strike=355.0,
                implied_volatility=0.25,
                quantity=1,
                entry_price=9.0,
                expiration_timestamp=now + 30 * day,
            ),
        ],
    ),
    market,
)

front = spread.calculate_curve(PnLCurveOptions(evaluation_timestamp=spread.earliest_expiration))
print(front.break_evens.prices, front.sampled_statistics)

stress = spread.calculate_envelope(
    PnLCurveOptions(spots=[340, 350, 360, 370]),
    [PnLScenario(volatility_shift=s) for s in (-0.05, 0.0, 0.05)],
)
print(list(stress.min_pnl), list(stress.max_pnl))
```

## Zero-Copy NumPy Integration for Batch Research

`floe-py` has zero external dependencies, returning standard-library `array('d')` buffers from `calculate_pnl_curves` and `calculate_pnl_surface`. In Jupyter notebooks or research pipelines where NumPy is installed, wrap the buffer directly without copying memory:

```python
import numpy as np
from floe import PnLBatchItem, PnLBatchOptions, PnLPriceRange, calculate_pnl_curves

batch = calculate_pnl_curves(
    [PnLBatchItem(prepared=p) for p in prepared_positions],
    PnLBatchOptions(
        price_range=PnLPriceRange(min=300.0, max=410.0, points=100),
        include_break_evens=False,
        include_statistics=False,
    ),
)

# Zero-copy 2D view of shape (num_positions, points_per_curve)
matrix = np.frombuffer(batch.pnl, dtype=np.float64).reshape(len(batch.rows), batch.points_per_curve)
spots = np.frombuffer(batch.grids[0], dtype=np.float64)
expected_pnl = matrix.mean(axis=1)
```

## Recalculate Trade Metrics and Margin for a Scenario

Combine `calculate_position_metrics`, `calculate_margin_requirement`, and `annualized_return` to evaluate a stressed scenario and compute annualized return on margin (ROM):

```python
import datetime as dt
from floe import (
    MarginOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PositionMetricsOptions,
    annualized_return,
    calculate_margin_requirement,
    calculate_position_metrics,
)

as_of = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
exp = as_of + 7 * 86_400_000

market = PnLMarketContext(spot=354.0, as_of_timestamp=as_of, risk_free_rate=0.04, dividend_yield=0.004)
iron_condor = PnLPosition(
    id="IC",
    symbol="AAPL",
    legs=[
        PnLOptionLeg(option_type="put", strike=335.0, expiration_timestamp=exp, quantity=1, entry_price=0.90, implied_volatility=0.272),
        PnLOptionLeg(option_type="put", strike=345.0, expiration_timestamp=exp, quantity=-1, entry_price=2.13, implied_volatility=0.260),
        PnLOptionLeg(option_type="call", strike=365.0, expiration_timestamp=exp, quantity=-1, entry_price=1.54, implied_volatility=0.243),
        PnLOptionLeg(option_type="call", strike=375.0, expiration_timestamp=exp, quantity=1, entry_price=0.44, implied_volatility=0.238),
    ],
)

m = calculate_position_metrics(
    iron_condor,
    market,
    PositionMetricsOptions(spot=348.0, volatility_shift=0.03, drift=0.12),
)
req = calculate_margin_requirement(iron_condor, market, MarginOptions(account="margin"))

if req.permitted and req.net_requirement and m.max_profit.kind == "finite" and m.days_to_expiration:
    rom = annualized_return(m.max_profit.amount / req.net_requirement, m.days_to_expiration)
    print(f"POP: {m.probability_of_profit * 100:.1f}% | EV: ${m.expected_value:.2f} | Net Margin: ${req.net_requirement:.2f} | Max ROM: {rom * 100:.1f}%")
```
