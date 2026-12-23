"use client";

import Link from "next/link";
import { useState } from "react";

const EXAMPLES = {
  "black-scholes": {
    title: "Black-Scholes Pricing",
    description: "Price calls and puts with floe's Black-Scholes implementation.",
    code: `from floe import BlackScholesParams, black_scholes

common = BlackScholesParams(
    spot=100.0,
    strike=105.0,
    time_to_expiry=0.25,
    risk_free_rate=0.05,
    volatility=0.20,
    option_type="call",
)

call_price = black_scholes(common)
put_price = black_scholes(
    BlackScholesParams(
        spot=common.spot,
        strike=common.strike,
        time_to_expiry=common.time_to_expiry,
        risk_free_rate=common.risk_free_rate,
        volatility=common.volatility,
        option_type="put",
    )
)

print(f"Call: {call_price:.2f}")
print(f"Put:  {put_price:.2f}")`,
  },
  greeks: {
    title: "Greeks",
    description: "Compute first, second, and third order Greeks.",
    code: `from floe import BlackScholesParams, calculate_greeks

g = calculate_greeks(
    BlackScholesParams(
        spot=100.0,
        strike=105.0,
        time_to_expiry=0.25,
        risk_free_rate=0.05,
        volatility=0.20,
        dividend_yield=0.01,
        option_type="call",
    )
)

print(g.price, g.delta, g.gamma, g.theta, g.vega, g.rho)
print(g.vanna, g.charm, g.volga, g.speed, g.zomma, g.color, g.ultima)`,
  },
  "iv-surfaces": {
    title: "IV Surfaces",
    description: "Build smoothed IV surfaces for calls and puts.",
    code: `import time

from floe import NormalizedOption, OptionChain, get_iv_surfaces

now = int(time.time() * 1000)
expiry = now + 30 * 24 * 60 * 60 * 1000

options = [
    NormalizedOption(strike=95, expiration_timestamp=expiry, option_type="call", bid=7.1, ask=7.3, mark=7.2, implied_volatility=0.22),
    NormalizedOption(strike=100, expiration_timestamp=expiry, option_type="call", bid=4.8, ask=5.0, mark=4.9, implied_volatility=0.20),
    NormalizedOption(strike=105, expiration_timestamp=expiry, option_type="call", bid=3.0, ask=3.2, mark=3.1, implied_volatility=0.19),
    NormalizedOption(strike=95, expiration_timestamp=expiry, option_type="put", bid=1.0, ask=1.2, mark=1.1, implied_volatility=0.24),
    NormalizedOption(strike=100, expiration_timestamp=expiry, option_type="put", bid=2.7, ask=2.9, mark=2.8, implied_volatility=0.21),
    NormalizedOption(strike=105, expiration_timestamp=expiry, option_type="put", bid=5.6, ask=5.8, mark=5.7, implied_volatility=0.20),
]

chain = OptionChain(
    symbol="SPY",
    spot=100.0,
    risk_free_rate=0.05,
    dividend_yield=0.01,
    options=options,
)

surfaces = get_iv_surfaces("totalvariance", chain, now)
print(f"Built {len(surfaces)} surfaces")`,
  },
  "dealer-exposures": {
    title: "Dealer Exposures",
    description: "Calculate canonical, state-weighted, and flow-delta exposures.",
    code: `import time

from floe import (
    ExposureCalculationOptions,
    NormalizedOption,
    OptionChain,
    calculate_gamma_vanna_charm_exposures,
    get_iv_surfaces,
)

now = int(time.time() * 1000)
expiry = now + 7 * 24 * 60 * 60 * 1000

options = [
    NormalizedOption(strike=440, expiration_timestamp=expiry, option_type="call", bid=13.1, ask=13.3, mark=13.2, open_interest=21000, implied_volatility=0.19),
    NormalizedOption(strike=440, expiration_timestamp=expiry, option_type="put", bid=2.8, ask=3.0, mark=2.9, open_interest=18000, implied_volatility=0.20),
    NormalizedOption(strike=445, expiration_timestamp=expiry, option_type="call", bid=9.0, ask=9.2, mark=9.1, open_interest=28000, implied_volatility=0.18),
    NormalizedOption(strike=445, expiration_timestamp=expiry, option_type="put", bid=4.9, ask=5.1, mark=5.0, open_interest=25000, implied_volatility=0.19),
    NormalizedOption(strike=450, expiration_timestamp=expiry, option_type="call", bid=5.7, ask=5.9, mark=5.8, open_interest=36000, implied_volatility=0.17),
    NormalizedOption(strike=450, expiration_timestamp=expiry, option_type="put", bid=8.3, ask=8.5, mark=8.4, open_interest=34000, implied_volatility=0.18),
]

chain = OptionChain(symbol="SPY", spot=447.5, risk_free_rate=0.05, dividend_yield=0.01, options=options)
surfaces = get_iv_surfaces("totalvariance", chain, now)
variants = calculate_gamma_vanna_charm_exposures(chain, surfaces, ExposureCalculationOptions(as_of_timestamp=now))

for exp in variants:
    print(exp.expiration, exp.canonical.total_net_exposure, exp.state_weighted.total_net_exposure)`,
  },
  "implied-pdf": {
    title: "Implied PDF",
    description: "Estimate risk-neutral distribution and range probabilities.",
    code: `import time

from floe import (
    NormalizedOption,
    estimate_implied_probability_distribution,
    get_probability_in_range,
    get_quantile,
)

expiry = int(time.time() * 1000) + 14 * 24 * 60 * 60 * 1000
calls = [
    NormalizedOption(strike=490, expiration_timestamp=expiry, option_type="call", bid=15.2, ask=15.5),
    NormalizedOption(strike=495, expiration_timestamp=expiry, option_type="call", bid=11.4, ask=11.7),
    NormalizedOption(strike=500, expiration_timestamp=expiry, option_type="call", bid=8.1, ask=8.4),
    NormalizedOption(strike=505, expiration_timestamp=expiry, option_type="call", bid=5.3, ask=5.6),
    NormalizedOption(strike=510, expiration_timestamp=expiry, option_type="call", bid=3.1, ask=3.4),
]

result = estimate_implied_probability_distribution("QQQ", 502.5, calls, int(time.time() * 1000))
if not result.success:
    raise RuntimeError(result.error)

dist = result.distribution
assert dist is not None

range_prob = get_probability_in_range(dist, 495, 510)
p90 = get_quantile(dist, 0.90)

print(dist.most_likely_price)
print(dist.expected_move)
print(range_prob)
print(p90)`,
  },
  "iv-vs-rv": {
    title: "IV vs RV",
    description: "Compare model-free implied vol with realized vol and vol-response z-score.",
    code: `import time

from floe import (
    NormalizedOption,
    PriceObservation,
    build_vol_response_observation,
    compute_model_free_iv,
    compute_realized_volatility,
    compute_vol_response_z_score,
)

now = int(time.time() * 1000)
expiry = now + 6 * 60 * 60 * 1000

options = [
    NormalizedOption(strike=595, expiration_timestamp=expiry, option_type="call", bid=5.2, ask=5.4),
    NormalizedOption(strike=595, expiration_timestamp=expiry, option_type="put", bid=0.5, ask=0.7),
    NormalizedOption(strike=600, expiration_timestamp=expiry, option_type="call", bid=2.1, ask=2.3),
    NormalizedOption(strike=600, expiration_timestamp=expiry, option_type="put", bid=2.0, ask=2.2),
    NormalizedOption(strike=605, expiration_timestamp=expiry, option_type="call", bid=0.7, ask=0.9),
    NormalizedOption(strike=605, expiration_timestamp=expiry, option_type="put", bid=5.3, ask=5.5),
]

iv_result = compute_model_free_iv(options, 600, 0.05, now)

ticks = [
    PriceObservation(price=600.0, timestamp=float(now - 300000)),
    PriceObservation(price=600.6, timestamp=float(now - 240000)),
    PriceObservation(price=599.8, timestamp=float(now - 180000)),
    PriceObservation(price=600.9, timestamp=float(now - 120000)),
    PriceObservation(price=601.2, timestamp=float(now - 60000)),
    PriceObservation(price=600.7, timestamp=float(now)),
]
rv_result = compute_realized_volatility(ticks)

obs = [
    build_vol_response_observation(0.22, 0.19, 600.8, now - 2000, 0.20, 600.1),
    build_vol_response_observation(0.23, 0.20, 601.1, now - 1000, 0.22, 600.8),
    build_vol_response_observation(0.24, 0.21, 601.4, now, 0.23, 601.1),
]
z = compute_vol_response_z_score(obs, None)

print(iv_result.implied_volatility, rv_result.realized_volatility)
print(z.signal, z.z_score)`,
  },
  "pnl-basic": {
    title: "Basic P&L",
    description: "Value a long call today (with Greeks) and at expiration (with exact break-even and bounds).",
    code: `import time
from floe import (
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPointOptions,
    PnLPosition,
    prepare_pnl_position,
)

now = int(time.time() * 1000)
expiry = now + 7 * 86_400_000

market = PnLMarketContext(spot=354.0, as_of_timestamp=now, risk_free_rate=0.04, dividend_yield=0.004)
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
            entry_price=4.53,
        )
    ],
)

prepared = prepare_pnl_position(long_call, market)
today = prepared.calculate_point(PnLPointOptions(spot=365.0, include_greeks=True))
curve = prepared.calculate_curve(PnLCurveOptions(evaluation_timestamp=expiry))

print(f"Today at $365: P&L \${today.pnl:.2f} | Delta {today.greeks.delta:.2f}")
print(f"Break-evens: {curve.break_evens.prices} | Max loss: \${curve.expiration_statistics.max_loss.amount:.2f}")`,
  },
  "pnl-multi": {
    title: "Multi-Leg P&L",
    description: "Analyze an AAPL iron condor's exact bounds and a calendar spread at its front expiration.",
    code: `import time
from floe import (
    PnLCurveOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    calculate_pnl_curve,
)

DAY_MS = 86_400_000
now = int(time.time() * 1000)
exp7 = now + 7 * DAY_MS
exp30 = now + 30 * DAY_MS
market = PnLMarketContext(spot=354.0, as_of_timestamp=now, risk_free_rate=0.04, dividend_yield=0.004)

condor = PnLPosition(
    id="IC",
    symbol="AAPL",
    legs=[
        PnLOptionLeg(option_type="put", strike=335.0, expiration_timestamp=exp7, quantity=1, entry_price=0.90, implied_volatility=0.272),
        PnLOptionLeg(option_type="put", strike=345.0, expiration_timestamp=exp7, quantity=-1, entry_price=2.13, implied_volatility=0.260),
        PnLOptionLeg(option_type="call", strike=365.0, expiration_timestamp=exp7, quantity=-1, entry_price=1.54, implied_volatility=0.243),
        PnLOptionLeg(option_type="call", strike=375.0, expiration_timestamp=exp7, quantity=1, entry_price=0.44, implied_volatility=0.238),
    ],
)
ic_curve = calculate_pnl_curve(condor, market, PnLCurveOptions(evaluation_timestamp=exp7))
print("Condor break-evens:", [round(x, 2) for x in ic_curve.break_evens.prices])
print("Max profit / loss:", ic_curve.expiration_statistics.max_profit.amount, ic_curve.expiration_statistics.max_loss.amount)

calendar = PnLPosition(
    id="LCCS",
    symbol="AAPL",
    legs=[
        PnLOptionLeg(option_type="call", strike=355.0, expiration_timestamp=exp7, quantity=-1, entry_price=4.53, implied_volatility=0.25),
        PnLOptionLeg(option_type="call", strike=355.0, expiration_timestamp=exp30, quantity=1, entry_price=10.95, implied_volatility=0.27),
    ],
)
cal_curve = calculate_pnl_curve(calendar, market, PnLCurveOptions(evaluation_timestamp=exp7))
print("Calendar front break-evens:", [round(x, 2) for x in cal_curve.break_evens.prices], cal_curve.break_evens.method)`,
  },
  "pnl-batch": {
    title: "Batch P&L",
    description: "Evaluate 100 option screener curves into a single packed array('d') buffer.",
    code: `import time
from floe import (
    PnLBatchItem,
    PnLBatchOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    PnLPriceRange,
    calculate_pnl_curves,
    prepare_pnl_position,
)

now = int(time.time() * 1000)
expiry = now + 7 * 86_400_000
market = PnLMarketContext(spot=354.0, as_of_timestamp=now, risk_free_rate=0.04)

items = [
    PnLBatchItem(
        prepared=prepare_pnl_position(
            PnLPosition(
                id=f"CALL-{i}",
                legs=[
                    PnLOptionLeg(
                        option_type="call",
                        strike=330.0 + (i % 10) * 5.0,
                        expiration_timestamp=expiry,
                        quantity=1,
                        entry_price=4.50,
                        implied_volatility=0.25,
                    )
                ],
            ),
            market,
        )
    )
    for i in range(100)
]

t0 = time.perf_counter()
batch = calculate_pnl_curves(
    items,
    PnLBatchOptions(
        price_range=PnLPriceRange(min=300.0, max=410.0, points=50),
        include_break_evens=False,
        include_statistics=False,
    ),
)
elapsed_ms = (time.perf_counter() - t0) * 1000.0
view = memoryview(batch.pnl)[0 : batch.points_per_curve]
print(f"{len(batch.rows)} curves ({len(batch.pnl)} doubles) in {elapsed_ms:.2f} ms | row 0 len={len(view)}")`,
  },
  "trade-metrics": {
    title: "Trade Metrics",
    description: "Compute lognormal finishing probabilities, POP, EV, reward-to-risk, Kelly fraction, and annualized returns.",
    code: `import datetime as dt
from floe import (
    AnnualizedReturnOptions,
    LognormalPriceParams,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    annualized_return,
    calculate_position_metrics,
    kelly_fraction,
    probability_of_finishing_above,
    probability_of_finishing_below,
    probability_of_finishing_between,
    reward_to_risk_ratio,
)

as_of = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
exp = as_of + 7 * 86_400_000

dist = LognormalPriceParams(
    spot=354.0,
    volatility=0.25,
    time_to_expiry=7.0 / 365.0,
    risk_free_rate=0.04,
    dividend_yield=0.004,
)
p_below = probability_of_finishing_below(343.0, dist)
p_between = probability_of_finishing_between(343.0, 365.0, dist)
p_above = probability_of_finishing_above(365.0, dist)
print(f"7d bands: <$343 {p_below*100:.1f}% | $343-$365 {p_between*100:.1f}% | >$365 {p_above*100:.1f}%")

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

m = calculate_position_metrics(iron_condor, market)
rr = reward_to_risk_ratio(m.max_profit.amount, m.max_loss.amount)
kf = kelly_fraction(m.probability_of_profit, m.average_profit / m.average_loss)
simple_ann = annualized_return(m.max_profit.amount / m.max_loss.amount, m.days_to_expiration)
compound_ann = annualized_return(
    m.max_profit.amount / m.max_loss.amount,
    m.days_to_expiration,
    AnnualizedReturnOptions(compounding="compound"),
)

print(f"IC POP: {m.probability_of_profit*100:.1f}% | EV: \${m.expected_value:.2f} | R:R: {rr:.2f}x | Kelly: {kf*100:.2f}%")
print(f"Max ROM simple: {simple_ann*100:.1f}% | compound: {compound_ann*100:.0f}%")`,
  },
  "margin-requirements": {
    title: "Margin Requirements",
    description: "Calculate Cboe Rule 10.3 / Regulation T initial margin across margin and cash accounts.",
    code: `import datetime as dt
from floe import (
    MarginOptions,
    PnLMarketContext,
    PnLOptionLeg,
    PnLPosition,
    calculate_margin_requirement,
)

as_of = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
exp = as_of + 7 * 86_400_000
market = PnLMarketContext(spot=354.0, as_of_timestamp=as_of, risk_free_rate=0.04, dividend_yield=0.004)

csp = PnLPosition(
    id="CSP",
    symbol="AAPL",
    legs=[
        PnLOptionLeg(option_type="put", strike=350.0, expiration_timestamp=exp, quantity=-1, entry_price=3.122),
    ],
)

for acct in ("margin", "cash"):
    req = calculate_margin_requirement(csp, market, MarginOptions(account=acct))
    if req.permitted:
        print(
            f"CSP ({acct}): initial=\${req.initial_requirement:.2f} "
            f"short_proceeds=\${req.short_proceeds:.2f} applied=\${req.proceeds_applied:.2f} "
            f"net=\${req.net_requirement:.2f}"
        )
    else:
        print(f"CSP ({acct}): not permitted ({req.reason})")

eur_spread = PnLPosition(
    id="EUR_PCS",
    symbol="SPX",
    legs=[
        PnLOptionLeg(option_type="put", strike=350.0, expiration_timestamp=exp, quantity=-1, entry_price=4.50),
        PnLOptionLeg(option_type="put", strike=340.0, expiration_timestamp=exp, quantity=1, entry_price=2.10),
    ],
)
eur_cash = calculate_margin_requirement(
    eur_spread,
    market,
    MarginOptions(account="cash", broad_based_index=True, exercise_style="european"),
)
print(f"European cash-settled spread (cash): permitted={eur_cash.permitted} net=\${eur_cash.net_requirement:.2f}")`,
  },
  "price-curves": {
    title: "Price Curves",
    description: "Compare lognormal, Gaussian, and Breeden-Litzenberger option-implied terminal densities overlaid on P&L coordinates.",
    code: `import datetime as dt
from floe import (
    BlackScholesParams,
    NormalizedOption,
    PnLCurveOptions,
    PnLOptionLeg,
    PnLPosition,
    PriceCurveOptions,
    PriceMarketContext,
    PriceModel,
    PriceRange,
    black_scholes,
    calculate_pnl_curve,
    calculate_price_curve,
)

now = int(dt.datetime(2026, 1, 5, 0, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)
eval_ts = now + 30 * 86_400_000
market = PriceMarketContext(spot=200.0, as_of_timestamp=now, risk_free_rate=0.04, dividend_yield=0.004)

# Reuse exact P&L coordinates for an aligned overlay.
pnl_curve = calculate_pnl_curve(
    PnLPosition(
        id="LC",
        legs=[PnLOptionLeg(option_type="call", strike=200.0, expiration_timestamp=eval_ts, quantity=1, entry_price=6.0)],
    ),
    market,
    PnLCurveOptions(evaluation_timestamp=eval_ts, price_range=PriceRange(min=150.0, max=250.0, points=50)),
)
spots = [p.spot for p in pnl_curve.points]

vol = 0.25
ln = calculate_price_curve(market, PriceCurveOptions(evaluation_timestamp=eval_ts, volatility=vol, spots=spots))
gs = calculate_price_curve(
    market,
    PriceCurveOptions(evaluation_timestamp=eval_ts, volatility=vol, model=PriceModel(kind="gaussian"), spots=spots),
)

calls = []
for k in range(150, 255, 5):
    mid = black_scholes(
        BlackScholesParams(
            spot=200.0, strike=float(k), time_to_expiry=30.0 / 365.0,
            volatility=vol, risk_free_rate=0.04, dividend_yield=0.004, option_type="call",
        )
    )
    calls.append(
        NormalizedOption(
            strike=float(k), option_type="call", underlying="AAPL",
            expiration_timestamp=eval_ts, bid=mid, ask=mid, mark=mid,
        )
    )

imp = calculate_price_curve(
    market,
    PriceCurveOptions(evaluation_timestamp=eval_ts, model=PriceModel(kind="implied", call_options=calls), spots=spots),
)

print(f"Lognormal 1s: [{ln.expected_moves.one_sigma.lower:.2f}, {ln.expected_moves.one_sigma.upper:.2f}] covered={ln.covered_probability*100:.2f}%")
print(f"Gaussian  1s: [{gs.expected_moves.one_sigma.lower:.2f}, {gs.expected_moves.one_sigma.upper:.2f}] SD={gs.standard_deviation:.2f}")
print(f"Implied   1s: [{imp.expected_moves.one_sigma.lower:.2f}, {imp.expected_moves.one_sigma.upper:.2f}] raw_mass={imp.diagnostics.raw_mass:.4f} clipped={imp.diagnostics.clipped_strikes}")`,
  },
} as const;

type ExampleKey = keyof typeof EXAMPLES;

export default function PlaygroundPage() {
  const [activeExample, setActiveExample] = useState<ExampleKey>("black-scholes");
  const [copied, setCopied] = useState(false);

  const example = EXAMPLES[activeExample];

  const handleCopy = async () => {
    await navigator.clipboard.writeText(example.code);
    setCopied(true);
    setTimeout(() => setCopied(false), 1500);
  };

  return (
    <main className="min-h-screen bg-gray-50">
      <header className="bg-white border-b border-gray-200">
        <div className="max-w-7xl mx-auto px-4 py-4 flex items-center justify-between">
          <div className="flex items-center gap-6">
            <Link href="/" className="font-mono text-2xl font-bold text-[#0073b7]">
              floe
            </Link>
            <span className="text-gray-300">|</span>
            <h1 className="text-lg font-medium">Playground</h1>
          </div>
          <nav className="flex gap-4">
            <Link href="/documentation" className="text-gray-600 hover:text-black transition-colors">
              Docs
            </Link>
            <Link href="/examples" className="text-gray-600 hover:text-black transition-colors">
              Examples
            </Link>
          </nav>
        </div>
      </header>

      <div className="max-w-7xl mx-auto px-4 py-8">
        <div className="mb-6">
          <div className="flex flex-wrap gap-2">
            {(Object.keys(EXAMPLES) as ExampleKey[]).map((key) => (
              <button
                key={key}
                onClick={() => setActiveExample(key)}
                className={`px-4 py-2 rounded-lg font-medium transition-colors ${
                  activeExample === key
                    ? "bg-[#0073b7] text-white"
                    : "bg-white border border-gray-200 text-gray-700 hover:border-gray-400"
                }`}
              >
                {EXAMPLES[key].title}
              </button>
            ))}
          </div>
          <p className="mt-3 text-gray-600">{example.description}</p>
        </div>

        <div className="rounded-lg overflow-hidden border border-gray-200 shadow-sm bg-[#0b1720]">
          <div className="flex items-center justify-between px-4 py-3 border-b border-[#1d3645] bg-[#122331]">
            <span className="font-mono text-xs text-[#9ecde0]">main.py</span>
            <button
              onClick={handleCopy}
              className="text-xs px-2 py-1 rounded bg-[#0073b7] text-white hover:bg-[#005a8f] transition-colors cursor-pointer"
            >
              {copied ? "Copied" : "Copy"}
            </button>
          </div>
          <pre className="p-5 overflow-x-auto text-sm leading-6 text-[#d7e7ef]">
            <code>{example.code}</code>
          </pre>
        </div>

        <div className="mt-8 bg-white rounded-lg border border-gray-200 p-6">
          <h2 className="font-mono text-lg font-semibold mb-3">Tips</h2>
          <ul className="text-gray-600 space-y-2 text-sm">
            <li>• These snippets are designed for server-side Python workflows</li>
            <li>
              • Install from GitHub until the 0.1.0 PyPI release is verified, then import from
              <code className="bg-gray-100 px-1 rounded ml-1">floe</code>
            </li>
            <li>
              • Check the <Link href="/documentation" className="text-[#0073b7] hover:underline">documentation</Link>
              for API details and signatures
            </li>
            <li>• Pass explicit millisecond timestamps to time-sensitive APIs where required</li>
          </ul>
        </div>
      </div>
    </main>
  );
}
