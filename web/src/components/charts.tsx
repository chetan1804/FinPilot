"use client";

import type { LucideIcon } from "lucide-react";
import { useState } from "react";

import { inr } from "@/lib/api";
import { titleCase } from "@/lib/text";

/** Dependency-free SVG charts for agent `ui` payloads and the dashboard. */

export type Bar = { label: string; value?: number; values?: number[] };

const SERIES = ["var(--series-1)", "var(--series-2)"];
const fmt = (v: number) => inr(v);
const short = (v: number) =>
  Math.abs(v) >= 1e5
    ? `₹${(v / 1e5).toFixed(1)}L`
    : Math.abs(v) >= 1e3
      ? `₹${(v / 1e3).toFixed(0)}k`
      : `₹${Math.round(v)}`;

function niceMax(v: number) {
  if (v <= 0) return 1;
  const p = 10 ** Math.floor(Math.log10(v));
  return Math.ceil(v / p) * p;
}

function Legend({ names }: { names: string[] }) {
  if (names.length < 2) return null;
  return (
    <div className="mb-2 flex flex-wrap gap-4 text-xs text-muted">
      {names.map((n, i) => (
        <span key={n} className="inline-flex items-center gap-1.5">
          <span className="h-2.5 w-2.5 rounded-sm" style={{ background: SERIES[i] }} aria-hidden />
          {titleCase(n)}
        </span>
      ))}
    </div>
  );
}

function Tooltip({ x, y, children }: { x: number | string; y: number; children: React.ReactNode }) {
  return (
    <div
      className="pointer-events-none absolute z-10 -translate-x-1/2 -translate-y-full rounded-md border border-border bg-background px-2 py-1 text-xs shadow-sm tabular"
      style={{ left: x, top: y - 6 }}
    >
      {children}
    </div>
  );
}

/** Horizontal bars (category labels read best horizontally); grouped when `values` is set. */
export function BarChart({
  bars,
  seriesNames = [],
  title,
}: {
  bars: Bar[];
  seriesNames?: string[];
  title?: string;
}) {
  const [hover, setHover] = useState<{ i: number; x: number; y: number } | null>(null);
  const rows = bars.slice(0, 12);
  const n = rows[0]?.values?.length ?? 1;
  const vals = rows.flatMap((b) => b.values ?? [b.value ?? 0]);
  const hasNeg = vals.some((v) => v < 0);
  const maxAbs = niceMax(Math.max(...vals.map(Math.abs), 0));
  const labelW = 120;
  const width = 560;
  const plotW = width - labelW - 64;
  const thick = n === 1 ? 18 : 12;
  const rowH = n * thick + (n - 1) * 2 + 14;
  const height = rows.length * rowH + 8;
  const zero = labelW + (hasNeg ? plotW / 2 : 0);
  const scale = (v: number) => (Math.abs(v) / maxAbs) * (hasNeg ? plotW / 2 : plotW);

  return (
    <figure className="relative w-full">
      {title && <figcaption className="mb-1 text-sm font-medium">{titleCase(title)}</figcaption>}
      <Legend names={seriesNames} />
      <svg viewBox={`0 0 ${width} ${height}`} className="w-full" role="img" aria-label={title}>
        <line x1={zero} x2={zero} y1={0} y2={height} stroke="var(--grid)" strokeWidth={1} />
        {rows.map((b, i) => {
          const y0 = i * rowH + 7;
          const series = b.values ?? [b.value ?? 0];
          return (
            <g
              key={b.label + i}
              onMouseMove={(e) => {
                const box = (e.currentTarget.ownerSVGElement as SVGSVGElement).getBoundingClientRect();
                setHover({ i, x: e.clientX - box.left, y: e.clientY - box.top });
              }}
              onMouseLeave={() => setHover(null)}
            >
              <rect x={0} y={y0 - 6} width={width} height={rowH} fill="transparent" />
              <text
                x={labelW - 8}
                y={y0 + (series.length * (thick + 2)) / 2 + 2}
                textAnchor="end"
                className="fill-[var(--muted)] text-[12px]"
              >
                {b.label.length > 18 ? `${b.label.slice(0, 17)}…` : b.label}
              </text>
              {series.map((v, j) => {
                const w = scale(v);
                const y = y0 + j * (thick + 2);
                const x = v >= 0 ? zero : zero - w;
                const d =
                  v >= 0
                    ? `M${x},${y}H${x + w - Math.min(4, w)}Q${x + w},${y} ${x + w},${y + Math.min(4, w)}V${y + thick - Math.min(4, w)}Q${x + w},${y + thick} ${x + w - Math.min(4, w)},${y + thick}H${x}Z`
                    : `M${zero},${y}H${x + Math.min(4, w)}Q${x},${y} ${x},${y + Math.min(4, w)}V${y + thick - Math.min(4, w)}Q${x},${y + thick} ${x + Math.min(4, w)},${y + thick}H${zero}Z`;
                return w > 0 ? <path key={j} d={d} fill={SERIES[j] ?? SERIES[0]} /> : null;
              })}
              {series.length === 1 && (
                <text
                  x={series[0] >= 0 ? zero + scale(series[0]) + 6 : zero - scale(series[0]) - 6}
                  y={y0 + thick / 2 + 4}
                  textAnchor={series[0] >= 0 ? "start" : "end"}
                  className="fill-[var(--foreground)] text-[11px] tabular"
                >
                  {short(series[0])}
                </text>
              )}
            </g>
          );
        })}
      </svg>
      {hover && rows[hover.i] && (
        <Tooltip x={hover.x} y={hover.y}>
          <div className="font-medium">{rows[hover.i].label}</div>
          {(rows[hover.i].values ?? [rows[hover.i].value ?? 0]).map((v, j) => (
            <div key={j} className="text-muted">
              {seriesNames[j] ? `${titleCase(seriesNames[j])}: ` : ""}
              <span className="text-foreground">{fmt(v)}</span>
            </div>
          ))}
        </Tooltip>
      )}
    </figure>
  );
}

/** Single-series line with crosshair tooltip. */
export function LineChart({
  points,
  title,
  hideTitle = false,
}: {
  points: [string, number][];
  title?: string;
  /** Keep the title as the accessible name only (when a card header already shows it). */
  hideTitle?: boolean;
}) {
  const [hover, setHover] = useState<number | null>(null);
  const width = 560;
  const height = 200;
  const pad = { l: 52, r: 12, t: 12, b: 26 };
  const max = niceMax(Math.max(...points.map((p) => p[1]), 0));
  const xs = (i: number) =>
    pad.l + (points.length < 2 ? 0 : (i / (points.length - 1)) * (width - pad.l - pad.r));
  const ys = (v: number) => pad.t + (1 - v / max) * (height - pad.t - pad.b);
  const d = points.map((p, i) => `${i ? "L" : "M"}${xs(i)},${ys(p[1])}`).join("");
  const ticks = [0, max / 2, max];
  const every = Math.max(1, Math.ceil(points.length / 6));

  return (
    <figure className="relative w-full">
      {title && !hideTitle && <figcaption className="mb-1 text-sm font-medium">{titleCase(title)}</figcaption>}
      <svg
        viewBox={`0 0 ${width} ${height}`}
        className="w-full"
        role="img"
        aria-label={title}
        onMouseMove={(e) => {
          const box = e.currentTarget.getBoundingClientRect();
          const x = ((e.clientX - box.left) / box.width) * width;
          const i = Math.round(((x - pad.l) / (width - pad.l - pad.r)) * (points.length - 1));
          setHover(Math.max(0, Math.min(points.length - 1, i)));
        }}
        onMouseLeave={() => setHover(null)}
      >
        {ticks.map((t) => (
          <g key={t}>
            <line x1={pad.l} x2={width - pad.r} y1={ys(t)} y2={ys(t)} stroke="var(--grid)" />
            <text x={pad.l - 6} y={ys(t) + 4} textAnchor="end" className="fill-[var(--muted)] text-[11px]">
              {short(t)}
            </text>
          </g>
        ))}
        {points.map((p, i) =>
          i % every === 0 ? (
            <text key={p[0]} x={xs(i)} y={height - 6} textAnchor="middle" className="fill-[var(--muted)] text-[11px]">
              {p[0].slice(0, 7)}
            </text>
          ) : null,
        )}
        <path d={d} fill="none" stroke="var(--series-1)" strokeWidth={2} strokeLinejoin="round" strokeLinecap="round" />
        {hover !== null && (
          <g>
            <line x1={xs(hover)} x2={xs(hover)} y1={pad.t} y2={height - pad.b} stroke="var(--muted)" strokeDasharray="3 3" />
            <circle cx={xs(hover)} cy={ys(points[hover][1])} r={4.5} fill="var(--series-1)" stroke="var(--surface-1)" strokeWidth={2} />
          </g>
        )}
      </svg>
      {hover !== null && (
        <Tooltip x={`${(xs(hover) / width) * 100}%`} y={0}>
          <div className="font-medium">{points[hover][0].slice(0, 10)}</div>
          <div>{fmt(points[hover][1])}</div>
        </Tooltip>
      )}
    </figure>
  );
}

export function StatTile({
  title,
  value,
  secondary,
  tone,
  icon: Icon,
}: {
  title: string;
  value: string;
  secondary?: Record<string, string>;
  tone?: "good" | "critical";
  icon?: LucideIcon;
}) {
  return (
    <div className="rounded-2xl border border-border bg-card p-4 shadow-card">
      <div className="flex items-center justify-between gap-2">
        <div className="text-xs font-medium text-muted">{titleCase(title)}</div>
        {Icon && (
          <span
            className={`rounded-lg p-1.5 ${tone === "critical" ? "bg-critical-soft text-critical" : tone === "good" ? "bg-good-soft text-good" : "bg-brand-soft text-brand"}`}
          >
            <Icon className="h-4 w-4" aria-hidden />
          </span>
        )}
      </div>
      <div className="mt-2 text-xl font-semibold tracking-tight tabular sm:text-2xl">
        {tone && !Icon && (
          <span
            className={`mr-2 inline-block h-2 w-2 rounded-full align-middle ${tone === "good" ? "bg-good" : "bg-critical"}`}
            aria-hidden
          />
        )}
        {value}
      </div>
      {secondary &&
        Object.entries(secondary).map(([k, v]) => (
          <div key={k} className="mt-0.5 text-xs text-muted">
            {titleCase(k)}: <span className="text-foreground tabular">{v}</span>
          </div>
        ))}
    </div>
  );
}

export function DataTable({
  columns,
  rows,
  title,
}: {
  columns: string[];
  rows: unknown[][];
  title?: string;
}) {
  const numeric = (v: unknown) => typeof v === "number" || (typeof v === "string" && /^-?\d+(\.\d+)?$/.test(v));
  return (
    <figure className="w-full overflow-x-auto">
      {title && <figcaption className="mb-1 text-sm font-medium">{titleCase(title)}</figcaption>}
      <table className="w-full text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted">
            {columns.map((c) => (
              <th key={c} className="px-2 py-1.5 font-medium">
                {titleCase(c)}
              </th>
            ))}
          </tr>
        </thead>
        <tbody>
          {rows.map((r, i) => (
            <tr key={i} className="border-b border-border/60 transition-colors last:border-0 hover:bg-panel/60">
              {r.map((v, j) => (
                <td key={j} className={`px-2 py-1.5 ${numeric(v) ? "text-right tabular" : ""}`}>
                  {v === null || v === undefined ? "—" : String(v)}
                </td>
              ))}
            </tr>
          ))}
        </tbody>
      </table>
      {!rows.length && <p className="px-2 py-3 text-sm text-muted">No rows.</p>}
    </figure>
  );
}

/** Render an agent tool-result `ui` payload. */
export function UiBlock({ ui }: { ui: Record<string, unknown> }) {
  const [showTable, setShowTable] = useState(false);
  const type = ui.type as string;
  const title = ui.title as string | undefined;
  if (type === "bar_chart") {
    const bars = (ui.bars as Bar[]) ?? [];
    return (
      <div>
        {showTable ? (
          <DataTable
            title={title}
            columns={["label", ...((ui.series_names as string[]) ?? ["value"])]}
            rows={bars.map((b) => [b.label, ...(b.values ?? [b.value])])}
          />
        ) : (
          <BarChart bars={bars} seriesNames={(ui.series_names as string[]) ?? []} title={title} />
        )}
        <button className="mt-2 text-xs font-medium text-brand hover:underline" onClick={() => setShowTable(!showTable)}>
          {showTable ? "Show chart" : "Show table"}
        </button>
      </div>
    );
  }
  if (type === "line_chart") {
    const series = (ui.series as { points: [string, number][] }[]) ?? [];
    return <LineChart points={series[0]?.points ?? []} title={title} />;
  }
  if (type === "stat") {
    const sec = Object.fromEntries(
      Object.entries((ui.secondary as Record<string, number>) ?? {}).map(([k, v]) => [k, fmt(v)]),
    );
    return <StatTile title={title ?? ""} value={fmt(ui.value as number)} secondary={sec} />;
  }
  if (type === "table") {
    return (
      <div>
        <DataTable title={title} columns={(ui.columns as string[]) ?? []} rows={(ui.rows as unknown[][]) ?? []} />
        {typeof ui.sql === "string" && (
          <details className="mt-1 text-xs text-muted">
            <summary className="cursor-pointer">SQL</summary>
            <pre className="mt-1 overflow-x-auto rounded bg-panel p-2 font-mono">{ui.sql}</pre>
          </details>
        )}
      </div>
    );
  }
  return null;
}

