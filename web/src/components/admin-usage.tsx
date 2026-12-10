"use client";

import { useEffect, useState } from "react";

import { BarChart, DataTable, LineChart, StatTile } from "@/components/charts";
import { ApiError, api } from "@/lib/api";

type Row = {
  key: string;
  calls: number;
  errors: number;
  cache_hits: number;
  prompt_tokens: number;
  completion_tokens: number;
  cost_usd: number;
  latency_ms_p50: number;
  latency_ms_p95: number;
};
type Day = { day: string; calls: number; errors: number; cache_hits: number; tokens: number; cost_usd: number };
type Report = {
  since: string;
  totals: Row;
  by_day: Day[];
  by_task_model: Row[];
  by_agent: Row[];
  recent_errors: { at: string; task: string; model: string; error: string }[];
};

const RANGES = [7, 30, 90] as const;
const pct = (n: number, d: number) => (d ? `${((100 * n) / d).toFixed(1)}%` : "–");
const ms = (v: number) => (v >= 1000 ? `${(v / 1000).toFixed(2)} s` : `${Math.round(v)} ms`);
const usd = (v: number) => `$${v.toFixed(v < 1 ? 4 : 2)}`;

function rowsOf(rows: Row[]) {
  return rows.map((r) => [
    r.key,
    r.calls,
    pct(r.errors, r.calls),
    pct(r.cache_hits, r.calls),
    (r.prompt_tokens + r.completion_tokens).toLocaleString("en-IN"),
    usd(r.cost_usd),
    ms(r.latency_ms_p50),
    ms(r.latency_ms_p95),
  ]);
}
const COLUMNS = ["Key", "Calls", "Errors", "Cache hits", "Tokens", "Cost", "p50", "p95"];

export function AdminUsage() {
  const [days, setDays] = useState<(typeof RANGES)[number]>(30);
  const [state, setState] = useState<{ days: number; report?: Report; error?: string } | null>(null);

  useEffect(() => {
    let live = true;
    api<Report>(`/admin/usage?days=${days}`)
      .then((report) => live && setState({ days, report }))
      .catch((e: unknown) => {
        if (!live) return;
        const msg = e instanceof ApiError && e.status === 403 ? "Admins only." : String((e as Error).message ?? e);
        setState({ days, error: msg });
      });
    return () => {
      live = false;
    };
  }, [days]);

  const loading = !state || state.days !== days;
  const r = state?.report;
  return (
    <div className="flex flex-col gap-6">
      <div className="flex flex-wrap items-baseline justify-between gap-2">
        <h1 className="text-xl font-semibold tracking-tight">LLM usage</h1>
        <div role="group" aria-label="Time range" className="flex gap-1">
          {RANGES.map((d) => (
            <button
              key={d}
              onClick={() => setDays(d)}
              aria-pressed={d === days}
              className={`rounded-md px-3 py-1 text-sm ${d === days ? "bg-panel font-medium" : "text-muted hover:text-foreground"}`}
            >
              {d} days
            </button>
          ))}
        </div>
      </div>
      {state?.error && <p className="text-critical">{state.error}</p>}
      {loading && !state?.error && (
        <p className="text-sm text-muted" role="status">
          Loading usage…
        </p>
      )}
      {r && !loading && (
        <>
          <div className="grid grid-cols-2 gap-3 md:grid-cols-4">
            <StatTile title="Calls" value={r.totals.calls.toLocaleString("en-IN")} secondary={{ since: r.since }} />
            <StatTile
              title="Error rate"
              value={pct(r.totals.errors, r.totals.calls)}
              tone={r.totals.errors / Math.max(1, r.totals.calls) > 0.05 ? "critical" : "good"}
              secondary={{ errors: String(r.totals.errors) }}
            />
            <StatTile
              title="Cache hit rate"
              value={pct(r.totals.cache_hits, r.totals.calls)}
              secondary={{ hits: String(r.totals.cache_hits) }}
            />
            <StatTile
              title="Latency p50"
              value={ms(r.totals.latency_ms_p50)}
              secondary={{ p95: ms(r.totals.latency_ms_p95), cost: usd(r.totals.cost_usd) }}
            />
          </div>
          {r.by_day.length > 1 && (
            <LineChart title="Calls per day" points={r.by_day.map((d) => [d.day.slice(5), d.calls])} />
          )}
          {r.by_agent.length > 0 && (
            <BarChart title="Calls by agent" bars={r.by_agent.slice(0, 10).map((a) => ({ label: a.key, value: a.calls }))} />
          )}
          <DataTable title="By task and model" columns={COLUMNS} rows={rowsOf(r.by_task_model)} />
          <DataTable title="By agent" columns={COLUMNS} rows={rowsOf(r.by_agent)} />
          {r.recent_errors.length > 0 && (
            <DataTable
              title="Recent errors"
              columns={["At", "Task", "Model", "Error"]}
              rows={r.recent_errors.map((e) => [e.at.slice(0, 19).replace("T", " "), e.task, e.model, e.error])}
            />
          )}
        </>
      )}
    </div>
  );
}
