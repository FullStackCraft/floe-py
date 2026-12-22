---
title: Trade Metrics & Margin
description: Compute lognormal finishing probabilities, POP, expected value, Kelly fractions, annualized returns, and Cboe Rule 10.3 / Regulation T margin requirements in Python.
order: 9
---

`floe.metrics` layers probability, return, sizing, and strategy-based margin analytics directly onto `floe.pnl`. Every example below uses the canonical AAPL \$354.00 dataset (`2026-11-30 21:00 UTC`), followed by a precomputed 18-strategy comparison table covering both margin and cash accounts.

## Lognormal Finishing Probabilities

Under Black-Scholes lognormal dynamics (defaulting to risk-neutral drift `risk_free_rate - dividend_yield = 3.6%`), compute the 7-day probability of finishing below \$343, between \$343 and \$365, or above \$365 at 25% annualized volatility:

```python
from floe import (
    LognormalPriceParams,
    probability_of_finishing_above,
    probability_of_finishing_below,
    probability_of_finishing_between,
)

params = LognormalPriceParams(
    spot=354.0,
    volatility=0.25,
    time_to_expiry=7.0 / 365.0,
    risk_free_rate=0.04,
    dividend_yield=0.004,
)

below = probability_of_finishing_below(343.0, params)
between = probability_of_finishing_between(343.0, 365.0, params)
above = probability_of_finishing_above(365.0, params)

print(f"Below $343: {below*100:.2f}% | Between $343-$365: {between*100:.2f}% | Above $365: {above*100:.2f}%")
```

**Output:**

```text
Below $343: 18.03% | Between $343-$365: 63.06% | Above $365: 18.91%
```

## Position Metrics, Kelly Sizing & Annualized ROM

`calculate_position_metrics` integrates the expiration payoff against the lognormal horizon density to produce exact analytic POP, EV, average profit/loss, reward-to-risk ratio, and Kelly fraction for same-expiration strategies (and Simpson quadrature over standard normal space for calendars and diagonals):

```python
from floe import (
    MarginOptions,
    annualized_return,
    calculate_margin_requirement,
    calculate_position_metrics,
    kelly_fraction,
    reward_to_risk_ratio,
)

m = calculate_position_metrics(iron_condor, market)
req = calculate_margin_requirement(iron_condor, market, MarginOptions(account="margin"))

rr = reward_to_risk_ratio(m.max_profit.amount, m.max_loss.amount)
kf = kelly_fraction(m.probability_of_profit, m.average_profit / m.average_loss)
simple_rom = annualized_return(m.max_profit.amount / req.net_requirement, m.days_to_expiration)

print(f"POP: {m.probability_of_profit*100:.2f}% · EV: ${m.expected_value:.2f} · R:R: {rr:.2f}x · Kelly: {kf*100:.2f}%")
print(
    f"Initial margin: ${req.initial_requirement:.2f} · Applied proceeds: ${req.proceeds_applied:.2f} · "
    f"Net margin: ${req.net_requirement:.2f} · Max ROM (simple): {simple_rom*100:.0f}%"
)
```

**Output:**

```text
POP: 67.74% · EV: -$7.64 · R:R: 0.30x · Kelly: -3.53%
Initial margin: $1060.02 · Applied proceeds: $293.39 · Net margin: $766.63 · Max ROM (simple): 1587%
```

## Margin vs Cash Account Rules

Short puts are cash-secured in cash accounts (proceeds are withheld from `proceeds_applied`), while uncovered calls and American-style spreads are only permitted in margin accounts:

```python
csp_margin = calculate_margin_requirement(csp, market, MarginOptions(account="margin"))
csp_cash = calculate_margin_requirement(csp, market, MarginOptions(account="cash"))
ic_cash = calculate_margin_requirement(iron_condor, market, MarginOptions(account="cash"))

print(f"CSP margin net: ${csp_margin.net_requirement:.2f} (short proceeds applied: ${csp_margin.proceeds_applied:.2f})")
print(f"CSP cash net:   ${csp_cash.net_requirement:.2f} (short proceeds applied: ${csp_cash.proceeds_applied:.2f})")
print(f"IC cash:        permitted={ic_cash.permitted} ({ic_cash.reason})")
```

**Output:**

```text
CSP margin net: $6680.00 (short proceeds applied: $312.20)
CSP cash net:   $35000.00 (short proceeds applied: $0.00)
IC cash:        permitted=False (Uncovered calls are not permitted in a cash account)
```

## Stressed Scenario Evaluation

Pass a `PositionMetricsOptions` override (`spot`, `volatility_shift`, `drift`) to compare baseline risk-neutral expectations against a custom macro view (`spot=348`, `drift=0.12`, `volatility_shift=0.03`):

```python
from floe import PositionMetricsOptions

stressed = calculate_position_metrics(
    iron_condor,
    market,
    PositionMetricsOptions(spot=348.0, volatility_shift=0.03, drift=0.12),
)
print(f"Stressed IC: POP {stressed.probability_of_profit*100:.2f}% · EV ${stressed.expected_value:.2f}")
```

**Output:**

```text
Stressed IC: POP 57.72% · EV -$102.44
```
