"use client";

import { useState } from "react";
import rawData from "@/lib/price-curves-data.json";

type ModelKind = "lognormal" | "gaussian" | "implied";

interface IntervalData {
  lower: number;
  upper: number;
  probability: number;
}

interface CurveData {
  model: ModelKind;
  mean: number;
  median: number;
  standardDeviation: number;
  coveredProbability: number;
  expectedMoves: {
    oneSigma: IntervalData;
    twoSigma: IntervalData;
    threeSigma: IntervalData;
  };
  diagnostics: {
    rawMass: number;
    clippedStrikes: number;
    minStrike: number;
    maxStrike: number;
  } | null;
  points: [number, number, number][];
}

interface StrategyEntry {
  id: string;
  name: string;
  priceRange: { min: number; max: number };
  breakEvens: number[];
  pnlPoints: [number, number][];
  curves: Record<ModelKind, CurveData>;
}

interface PriceCurvesDataset {
  symbol: string;
  spot: number;
  days: number;
  volatility: number;
  riskFreeRate: number;
  dividendYield: number;
  asOfISO: string;
  strategies: StrategyEntry[];
}

const DATA = rawData as unknown as PriceCurvesDataset;
const MODELS: ModelKind[] = ["lognormal", "gaussian", "implied"];
const INK: Record<ModelKind, string> = {
  lognormal: "#0073b7",
  gaussian: "#7c3aed",
  implied: "#00796b",
};

const money = (v: number) =>
  (v < -1e-9 ? "-$" : "$") +
  Math.abs(v).toLocaleString("en-US", { minimumFractionDigits: 2, maximumFractionDigits: 2 });

export function PriceCurves() {
  const [strategyId, setStrategyId] = useState("IC");
  const [model, setModel] = useState<ModelKind>("lognormal");
  const [compareAll, setCompareAll] = useState(true);
  const [showBands, setShowBands] = useState(true);

  const strategy = DATA.strategies.find((s) => s.id === strategyId) ?? DATA.strategies[0];
  const selected = strategy.curves[model];
  const shown = compareAll ? MODELS.map((m) => strategy.curves[m]) : [selected];

  const width = 680;
  const height = 290;
  const pad = { left: 58, right: 64, top: 24, bottom: 38 };
  const plotW = width - pad.left - pad.right;
  const plotH = height - pad.top - pad.bottom;

  const minX = strategy.priceRange.min;
  const maxX = strategy.priceRange.max;
  const peakD = Math.max(...shown.flatMap((c) => c.points.map((p) => p[1])), 1e-6);
  const minPnL = Math.min(0, ...strategy.pnlPoints.map((p) => p[1]));
  const maxPnL = Math.max(0, ...strategy.pnlPoints.map((p) => p[1]));

  const sx = (x: number) => pad.left + ((x - minX) / (maxX - minX || 1)) * plotW;
  const syD = (d: number) => pad.top + plotH - (d / peakD) * plotH;
  const syP = (v: number) => pad.top + plotH - ((v - minPnL) / (maxPnL - minPnL || 1)) * plotH;

  const intervals = [
    selected.expectedMoves.oneSigma,
    selected.expectedMoves.twoSigma,
    selected.expectedMoves.threeSigma,
  ];

  return (
    <section className="not-prose mt-8 border-t border-gray-200 pt-8 space-y-5">
      <div>
        <h2 className="font-mono text-2xl font-bold text-gray-900">
          Dual-Axis Terminal Density &amp; Expiration P&amp;L
        </h2>
        <p className="mt-1 text-sm text-gray-600">
          Precomputed with <code className="bg-gray-100 px-1 rounded">floe.price</code> and{" "}
          <code className="bg-gray-100 px-1 rounded">floe.pnl</code> ({DATA.symbol} {money(DATA.spot)},{" "}
          {DATA.days}d, {(DATA.volatility * 100).toFixed(0)}% base vol; implied calls mix 85% / 150% vol weighted 80/20).
        </p>
      </div>

      <div className="flex flex-wrap items-center gap-4 rounded-lg border border-gray-200 bg-gray-50 p-4 text-sm">
        <label className="flex items-center gap-2">
          <span className="font-medium text-gray-700">Strategy</span>
          <select
            value={strategyId}
            onChange={(e) => setStrategyId(e.target.value)}
            className="rounded border border-gray-300 bg-white px-2.5 py-1.5"
          >
            {DATA.strategies.map((s) => (
              <option key={s.id} value={s.id}>
                {s.id} · {s.name}
              </option>
            ))}
          </select>
        </label>

        <label className="flex items-center gap-2">
          <span className="font-medium text-gray-700">Model</span>
          <select
            value={model}
            onChange={(e) => setModel(e.target.value as ModelKind)}
            className="rounded border border-gray-300 bg-white px-2.5 py-1.5 capitalize"
          >
            {MODELS.map((m) => (
              <option key={m} value={m}>
                {m}
              </option>
            ))}
          </select>
        </label>

        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={compareAll} onChange={(e) => setCompareAll(e.target.checked)} />
          <span>Compare all models</span>
        </label>

        <label className="flex items-center gap-1.5">
          <input type="checkbox" checked={showBands} onChange={(e) => setShowBands(e.target.checked)} />
          <span>1σ / 2σ / 3σ bands</span>
        </label>
      </div>

      <figure className="rounded-lg border border-gray-200 bg-white p-3">
        <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img" aria-label="Price curves overlaid on expiration P&L">
          {showBands &&
            intervals.map((b, i) => {
              const x1 = sx(Math.max(minX, b.lower));
              const x2 = sx(Math.min(maxX, b.upper));
              return (
                <rect
                  key={i}
                  x={x1}
                  width={Math.max(0, x2 - x1)}
                  y={pad.top}
                  height={plotH}
                  fill={INK[model]}
                  opacity="0.08"
                />
              );
            })}

          <g fontSize="10" fill="#475569">
            <text x={pad.left} y={13}>Density / $</text>
            <text x={width - pad.right} y={13} textAnchor="end">P&amp;L ($)</text>
            {[0, 0.25, 0.5, 0.75, 1].map((t) => {
              const y = pad.top + plotH * (1 - t);
              return (
                <g key={t}>
                  <line x1={pad.left} x2={width - pad.right} y1={y} y2={y} stroke="#e2e8f0" />
                  <text x={pad.left - 6} y={y + 3} textAnchor="end">{(peakD * t).toFixed(4)}</text>
                  <text x={width - pad.right + 6} y={y + 3}>{Math.round(minPnL + t * (maxPnL - minPnL))}</text>
                  <text x={pad.left + plotW * t} y={height - 16} textAnchor="middle">
                    {(minX + t * (maxX - minX)).toFixed(0)}
                  </text>
                </g>
              );
            })}
          </g>

          <line x1={pad.left} x2={width - pad.right} y1={syP(0)} y2={syP(0)} stroke="#94a3b8" strokeDasharray="2 2" />
          <line x1={sx(DATA.spot)} x2={sx(DATA.spot)} y1={pad.top} y2={pad.top + plotH} stroke="#64748b" strokeDasharray="3 3" />

          <polyline
            fill="none"
            stroke="#111827"
            strokeWidth={2}
            strokeDasharray="6 4"
            points={strategy.pnlPoints.map((p) => `${sx(p[0]).toFixed(1)},${syP(p[1]).toFixed(1)}`).join(" ")}
          />

          {shown.map((c) => (
            <polyline
              key={c.model}
              fill="none"
              stroke={INK[c.model]}
              strokeWidth={2.2}
              points={c.points.map((p) => `${sx(p[0]).toFixed(1)},${syD(p[1]).toFixed(1)}`).join(" ")}
            />
          ))}
        </svg>

        <div className="mt-2 flex flex-wrap gap-4 text-xs text-gray-600 px-2">
          <span className="flex items-center gap-1.5">
            <span className="inline-block w-5 border-t-2 border-dashed border-gray-900" />
            Expiration P&amp;L
          </span>
          {shown.map((c) => (
            <span key={c.model} className="flex items-center gap-1.5 capitalize">
              <span className="inline-block w-4 h-0.5" style={{ backgroundColor: INK[c.model] }} />
              {c.model}
            </span>
          ))}
        </div>
      </figure>

      <div className="grid grid-cols-2 sm:grid-cols-4 gap-3 text-xs font-mono">
        <div className="rounded border border-gray-200 bg-white p-3">
          <div className="font-sans text-gray-500">Mean</div>
          <div className="text-sm font-semibold">{money(selected.mean)}</div>
        </div>
        <div className="rounded border border-gray-200 bg-white p-3">
          <div className="font-sans text-gray-500">Median</div>
          <div className="text-sm font-semibold">{money(selected.median)}</div>
        </div>
        <div className="rounded border border-gray-200 bg-white p-3">
          <div className="font-sans text-gray-500">Std. Dev.</div>
          <div className="text-sm font-semibold">{money(selected.standardDeviation)}</div>
        </div>
        <div className="rounded border border-gray-200 bg-white p-3">
          <div className="font-sans text-gray-500">Covered Prob.</div>
          <div className="text-sm font-semibold">{(selected.coveredProbability * 100).toFixed(2)}%</div>
        </div>
      </div>

      <div className="flex flex-wrap gap-4 text-xs text-gray-700 font-mono">
        <span>1σ (68.3%): {money(selected.expectedMoves.oneSigma.lower)} – {money(selected.expectedMoves.oneSigma.upper)}</span>
        <span>2σ (95.5%): {money(selected.expectedMoves.twoSigma.lower)} – {money(selected.expectedMoves.twoSigma.upper)}</span>
        <span>3σ (99.7%): {money(selected.expectedMoves.threeSigma.lower)} – {money(selected.expectedMoves.threeSigma.upper)}</span>
        {selected.diagnostics && (
          <span>
            raw_mass={selected.diagnostics.rawMass.toFixed(6)} · clipped={selected.diagnostics.clippedStrikes}
          </span>
        )}
      </div>
    </section>
  );
}
