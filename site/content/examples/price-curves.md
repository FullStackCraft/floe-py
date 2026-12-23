---
title: Price Curves
description: Compare lognormal, Gaussian, and Breeden-Litzenberger option-implied terminal price distributions overlaid on expiration P&L.
order: 10
---

`floe.price` computes terminal density per dollar, cumulative probabilities (CDF), and equal-tail `1σ` / `2σ` / `3σ` expected-move intervals on the exact same underlying price grid as `floe.pnl`. Below is a walkthrough using a 30-day AAPL \$200 scenario (`2026-01-05 00:00 UTC`, 25% base volatility, and an 80/20 mixture of 85%/150% volatility calls for heavier tails), followed by dual-axis overlay diagrams.

## Lognormal, Gaussian, and Option-Implied Curves

```python
from floe import PriceCurveOptions, PriceModel, calculate_price_curve

vol = 0.25
ln = calculate_price_curve(market, PriceCurveOptions(evaluation_timestamp=eval_ts, volatility=vol, spots=spots))
gs = calculate_price_curve(
    market,
    PriceCurveOptions(evaluation_timestamp=eval_ts, volatility=vol, model=PriceModel(kind="gaussian"), spots=spots),
)
imp = calculate_price_curve(
    market,
    PriceCurveOptions(evaluation_timestamp=eval_ts, model=PriceModel(kind="implied", call_options=call_options), spots=spots),
)

print(
    f"Lognormal: mean=${ln.mean:.2f} median=${ln.median:.2f} SD=${ln.standard_deviation:.2f} "
    f"1σ=[${ln.expected_moves.one_sigma.lower:.2f}, ${ln.expected_moves.one_sigma.upper:.2f}]"
)
print(
    f"Gaussian:  mean=${gs.mean:.2f} SD=${gs.standard_deviation:.2f} "
    f"1σ=[${gs.expected_moves.one_sigma.lower:.2f}, ${gs.expected_moves.one_sigma.upper:.2f}]"
)
print(
    f"Implied:   mean=${imp.mean:.2f} median=${imp.median:.2f} SD=${imp.standard_deviation:.2f} "
    f"raw_mass={imp.diagnostics.raw_mass:.6f} clipped={imp.diagnostics.clipped_strikes}"
)
```

**Output:**

```text
Lognormal: mean=$200.00 median=$199.49 SD=$14.35 1σ=[$185.69, $214.31]
Gaussian:  mean=$200.00 SD=$14.33 1σ=[$185.67, $214.33]
Implied:   mean=$200.59 median=$200.12 SD=$14.60 raw_mass=0.999986 clipped=0
```
