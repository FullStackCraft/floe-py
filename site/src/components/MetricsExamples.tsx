"use client";

import { useState } from "react";
import rawData from "@/lib/metrics-aapl-data.json";

interface LegInfo {
  type: "stock" | "option";
  optionType?: "call" | "put";
  quantity: number;
  strike?: number;
  days?: number;
  expirationDate?: string;
  impliedVolatility?: number;
  entryPrice: number;
}

interface MarginComponent {
  rule: string;
  legs: number[];
  amount: number;
}

interface MarginSummary {
  permitted: boolean;
  reason: string | null;
  initialRequirement: number | null;
  shortProceeds: number;
  proceedsApplied: number;
  netRequirement: number | null;
  components: MarginComponent[];
}

interface StrategyEntry {
  id: string;
  name: string;
  legs: LegInfo[];
  metrics: {
    totalEntryCost: number;
    daysToExpiration: number | null;
    method: string;
    maxProfit: number | "unlimited";
    maxLoss: number | "unlimited";
    breakEvens: number[];
    volatility: number | null;
    drift: number;
    probabilityOfProfit: number | null;
    expectedValue: number | null;
    averageProfit: number | null;
    averageLoss: number | null;
    rewardToRiskRatio: number | null;
    kellyFraction: number | null;
    simpleRomMargin: number | null;
    compoundRomMargin: number | null;
    simpleRomCash: number | null;
    greeks: { delta: number; gamma: number; theta: number; vega: number; rho: number };
  };
  stressed: {
    probabilityOfProfit: number | null;
    expectedValue: number | null;
    kellyFraction: number | null;
  };
  margin: MarginSummary;
  cash: MarginSummary;
}

interface MetricsDataset {
  symbol: string;
  spot: number;
  asOfISO: string;
  riskFreeRate: number;
  dividendYield: number;
  riskNeutralDrift: number;
  scenario: { spot: number; drift: number; volatilityShift: number };
  band7d: {
    lower: number;
    upper: number;
    volatility: number;
    below: number;
    between: number;
    above: number;
  };
  strategies: StrategyEntry[];
}

const DATA = rawData as unknown as MetricsDataset;

const money = (v: number | null | undefined) => {
  if (v === null || v === undefined) return "—";
  return (
    (v < -1e-9 ? "-$" : "$") +
    Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  );
};

const signedMoney = (v: number | null | undefined) => {
  if (v === null || v === undefined) return "—";
  return (
    (v > 1e-9 ? "+" : v < -1e-9 ? "-" : "") +
    "$" +
    Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 })
  );
};

const pct = (v: number | null | undefined, digits = 1) =>
  v === null || v === undefined ? "—" : `${(v * 100).toFixed(digits)}%`;

const formatBound = (b: number | "unlimited") => (b === "unlimited" ? "Unlimited" : money(b));

function buildPythonSnippet(s: StrategyEntry, account: "margin" | "cash"): string {
  const legLines = s.legs.map((l) => {
    if (l.type === "stock") {
      return `        PnLStockLeg(quantity=${l.quantity}, entry_price=${l.entryPrice.toFixed(2)}),`;
    }
    const iv = l.impliedVolatility !== undefined ? `, implied_volatility=${l.impliedVolatility.toFixed(4)}` : "";
    return `        PnLOptionLeg(option_type="${l.optionType}", strike=${l.strike?.toFixed(2)}, expiration_timestamp=as_of + ${l.days} * DAY_MS, quantity=${l.quantity}, entry_price=${l.entryPrice.toFixed(4)}${iv}),`;
  });

  const imports = [
    "MarginOptions",
    "PnLMarketContext",
    ...(s.legs.some((l) => l.type === "option") ? ["PnLOptionLeg"] : []),
    "PnLPosition",
    ...(s.legs.some((l) => l.type === "stock") ? ["PnLStockLeg"] : []),
    "calculate_margin_requirement",
    "calculate_position_metrics",
  ];

  return [
    "import datetime as dt",
    "from floe import (",
    ...imports.map((name) => `    ${name},`),
    ")",
    "",
    "DAY_MS = 86_400_000",
    "as_of = int(dt.datetime(2026, 11, 30, 21, 0, tzinfo=dt.timezone.utc).timestamp() * 1000)",
    `market = PnLMarketContext(spot=${DATA.spot.toFixed(2)}, as_of_timestamp=as_of, risk_free_rate=${DATA.riskFreeRate}, dividend_yield=${DATA.dividendYield})`,
    "position = PnLPosition(",
    `    id="${s.id}",`,
    `    symbol="${DATA.symbol}",`,
    "    legs=[",
    ...legLines,
    "    ],",
    ")",
    "",
    "m = calculate_position_metrics(position, market)",
    `req = calculate_margin_requirement(position, market, MarginOptions(account="${account}"))`,
    `print(f"${s.id}: POP={m.probability_of_profit*100:.2f}% EV=\${m.expected_value:.2f} permitted={req.permitted}")`,
  ].join("\n");
}

export function MetricsExamples() {
  const [account, setAccount] = useState<"margin" | "cash">("margin");
  const [view, setView] = useState<"baseline" | "stressed">("baseline");
  const [selectedId, setSelectedId] = useState<string>("IC");

  const focused = DATA.strategies.find((s) => s.id === selectedId) ?? DATA.strategies[0];
  const req = account === "margin" ? focused.margin : focused.cash;
  const focusedRom = account === "margin" ? focused.metrics.simpleRomMargin : focused.metrics.simpleRomCash;

  return (
    <section className="not-prose mt-10 border-t border-gray-200 pt-8 space-y-6">
      <div>
        <h2 className="font-mono text-2xl font-bold text-gray-900">
          AAPL 18-Strategy Metrics &amp; Margin Table
        </h2>
        <p className="mt-1 text-sm text-gray-600">
          Precomputed with <code className="bg-gray-100 px-1 rounded">floe.metrics</code> around AAPL{" "}
          {money(DATA.spot)} ({DATA.asOfISO}, r = {(DATA.riskFreeRate * 100).toFixed(1)}%, q ={" "}
          {(DATA.dividendYield * 100).toFixed(1)}%). Switch between margin and cash accounts or baseline vs
          stressed scenario ({money(DATA.scenario.spot)}, {(DATA.scenario.drift * 100).toFixed(0)}% drift, +
          {(DATA.scenario.volatilityShift * 100).toFixed(0)}% vol shift).
        </p>
      </div>

      {/* Controls */}
      <div className="flex flex-wrap gap-4 items-center rounded-lg border border-gray-200 bg-gray-50 p-4 text-sm">
        <label className="flex items-center gap-2">
          <span className="font-medium text-gray-700">Account</span>
          <select
            value={account}
            onChange={(e) => setAccount(e.target.value as "margin" | "cash")}
            className="rounded border border-gray-300 bg-white px-2.5 py-1.5"
          >
            <option value="margin">Margin (Reg T / Cboe 10.3)</option>
            <option value="cash">Cash</option>
          </select>
        </label>

        <label className="flex items-center gap-2">
          <span className="font-medium text-gray-700">Scenario</span>
          <select
            value={view}
            onChange={(e) => setView(e.target.value as "baseline" | "stressed")}
            className="rounded border border-gray-300 bg-white px-2.5 py-1.5"
          >
            <option value="baseline">Baseline (spot {money(DATA.spot)}, RN drift {(DATA.riskNeutralDrift * 100).toFixed(1)}%)</option>
            <option value="stressed">
              Stressed (spot {money(DATA.scenario.spot)}, drift {(DATA.scenario.drift * 100).toFixed(0)}%, vol +
              {(DATA.scenario.volatilityShift * 100).toFixed(0)}%)
            </option>
          </select>
        </label>
      </div>

      {/* 7-day band card */}
      <div className="rounded-lg border border-gray-200 bg-white p-4">
        <div className="text-xs font-mono uppercase tracking-wide text-gray-500 mb-2">
          7-Day Lognormal Price Probabilities (±3% around {money(DATA.spot)}, σ = {(DATA.band7d.volatility * 100).toFixed(0)}%)
        </div>
        <div className="grid grid-cols-3 gap-4 text-sm">
          <div>
            <div className="text-gray-500">Below {money(DATA.band7d.lower)}</div>
            <div className="font-mono text-lg font-semibold text-gray-900">{pct(DATA.band7d.below)}</div>
          </div>
          <div>
            <div className="text-gray-500">
              Between {money(DATA.band7d.lower)}–{money(DATA.band7d.upper)}
            </div>
            <div className="font-mono text-lg font-semibold text-gray-900">{pct(DATA.band7d.between)}</div>
          </div>
          <div>
            <div className="text-gray-500">Above {money(DATA.band7d.upper)}</div>
            <div className="font-mono text-lg font-semibold text-gray-900">{pct(DATA.band7d.above)}</div>
          </div>
        </div>
      </div>

      {/* Strategy table */}
      <div className="overflow-x-auto rounded-lg border border-gray-200 bg-white">
        <table className="min-w-full text-xs">
          <thead className="bg-gray-50 text-left font-medium text-gray-600 border-b border-gray-200">
            <tr>
              <th className="px-3 py-2.5">Strategy</th>
              <th className="px-3 py-2.5 text-right">DTE</th>
              <th className="px-3 py-2.5 text-right">POP</th>
              <th className="px-3 py-2.5 text-right">EV</th>
              <th className="px-3 py-2.5 text-right">R:R</th>
              <th className="px-3 py-2.5 text-right">Kelly</th>
              <th className="px-3 py-2.5 text-right">Net Req.</th>
              <th className="px-3 py-2.5 text-right">Max ROM (Ann.)</th>
            </tr>
          </thead>
          <tbody className="divide-y divide-gray-100 font-mono">
            {DATA.strategies.map((s) => {
              const selected = s.id === focused.id;
              const rowReq = account === "margin" ? s.margin : s.cash;
              const popVal = view === "baseline" ? s.metrics.probabilityOfProfit : s.stressed.probabilityOfProfit;
              const evVal = view === "baseline" ? s.metrics.expectedValue : s.stressed.expectedValue;
              const kellyVal = view === "baseline" ? s.metrics.kellyFraction : s.stressed.kellyFraction;
              const romVal = account === "margin" ? s.metrics.simpleRomMargin : s.metrics.simpleRomCash;
              return (
                <tr
                  key={s.id}
                  onClick={() => setSelectedId(s.id)}
                  className={`cursor-pointer transition-colors ${selected ? "bg-sky-50/70" : "hover:bg-gray-50"}`}
                >
                  <td className="px-3 py-2 font-sans">
                    <span className="font-mono font-semibold text-gray-900">{s.id}</span>{" "}
                    <span className="text-gray-600">{s.name}</span>
                  </td>
                  <td className="px-3 py-2 text-right text-gray-600">
                    {s.metrics.daysToExpiration !== null ? `${s.metrics.daysToExpiration.toFixed(0)}d` : "—"}
                  </td>
                  <td className="px-3 py-2 text-right font-semibold text-gray-900">{pct(popVal)}</td>
                  <td
                    className={`px-3 py-2 text-right ${(evVal ?? 0) >= 0 ? "text-emerald-700" : "text-rose-700"}`}
                  >
                    {signedMoney(evVal)}
                  </td>
                  <td className="px-3 py-2 text-right text-gray-700">
                    {s.metrics.rewardToRiskRatio !== null ? `${s.metrics.rewardToRiskRatio.toFixed(2)}×` : "—"}
                  </td>
                  <td className="px-3 py-2 text-right text-gray-700">{pct(kellyVal)}</td>
                  <td className="px-3 py-2 text-right">
                    {rowReq.permitted ? (
                      <span className="font-semibold text-gray-900">{money(rowReq.netRequirement)}</span>
                    ) : (
                      <span className="text-rose-600 font-sans">Not permitted</span>
                    )}
                  </td>
                  <td className="px-3 py-2 text-right text-gray-700">{pct(romVal, 0)}</td>
                </tr>
              );
            })}
          </tbody>
        </table>
      </div>

      {/* Selected breakdown */}
      <div className="rounded-lg border border-gray-200 bg-gray-50 p-4 text-sm space-y-3">
        <div className="font-mono font-semibold text-gray-900">
          Selected: {focused.id} · {focused.name} ({focused.metrics.method} metrics · max profit{" "}
          {formatBound(focused.metrics.maxProfit)} / max loss {formatBound(focused.metrics.maxLoss)})
        </div>
        {req.permitted ? (
          <div className="grid grid-cols-1 sm:grid-cols-2 lg:grid-cols-4 gap-3 text-xs font-mono">
            <div className="rounded bg-white p-2.5 border border-gray-200">
              <div className="text-gray-500 font-sans">Initial requirement</div>
              <div className="text-sm font-semibold">{money(req.initialRequirement)}</div>
            </div>
            <div className="rounded bg-white p-2.5 border border-gray-200">
              <div className="text-gray-500 font-sans">Short proceeds (applied)</div>
              <div className="text-sm font-semibold">
                {money(req.shortProceeds)} ({money(req.proceedsApplied)})
              </div>
            </div>
            <div className="rounded bg-white p-2.5 border border-gray-200">
              <div className="text-gray-500 font-sans">Net cash / margin call</div>
              <div className="text-sm font-semibold">{money(req.netRequirement)}</div>
            </div>
            <div className="rounded bg-white p-2.5 border border-gray-200">
              <div className="text-gray-500 font-sans">Max ROM (simple)</div>
              <div className="text-sm font-semibold">{pct(focusedRom, 0)}</div>
            </div>
          </div>
        ) : (
          <p className="text-rose-700 text-xs">{req.reason}</p>
        )}
        {req.components.length > 0 && (
          <div className="text-xs text-gray-600">
            <span className="font-medium text-gray-800">Margin components: </span>
            {req.components.map((c) => `${c.rule} (legs [${c.legs.join(", ")}]): ${money(c.amount)}`).join(" · ")}
          </div>
        )}
        <details className="rounded border border-gray-200 bg-white p-3">
          <summary className="cursor-pointer font-mono text-xs font-semibold text-gray-800">
            Python snippet for {focused.id} ({account} account)
          </summary>
          <pre className="mt-3 overflow-x-auto rounded bg-[#0b1720] p-4 text-xs leading-5 text-[#d7e7ef]">
            <code>{buildPythonSnippet(focused, account)}</code>
          </pre>
        </details>
      </div>
    </section>
  );
}
