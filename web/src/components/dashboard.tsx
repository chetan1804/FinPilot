"use client";

import Link from "next/link";
import { useEffect, useState } from "react";

import { BarChart, DataTable, LineChart, StatTile } from "@/components/charts";
import { api, inr } from "@/lib/api";

type Group = { key: string; total: string; share_pct: string };
type Summary = { total: string; transaction_count: number; groups: Group[] };
type Forecast = { projected_total: string; spent_to_date: string; low: string; high: string; budget: string | null };
type Budget = { category: string; limit: string; spent: string; used_pct: string; projected_over: string | null };
type Subs = { total_monthly_cost: string; subscriptions: { merchant: string; monthly_cost: string; next_expected: string | null }[] };
type Anomalies = { anomalies: { posted_at: string; merchant: string; amount: string; reason: string }[] };

function monthBounds(offset = 0) {
  const d = new Date();
  const start = new Date(d.getFullYear(), d.getMonth() + offset, 1);
  const end = new Date(d.getFullYear(), d.getMonth() + offset + 1, 0);
  const iso = (x: Date) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  return { start: iso(start), end: iso(end) };
}

export function Dashboard() {
  const [data, setData] = useState<{
    month: Summary;
    trend: Summary;
    forecast: Forecast | null;
    budgets: Budget[];
    subs: Subs;
    anomalies: Anomalies;
  } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const m = monthBounds(0);
    const year = monthBounds(-11);
    Promise.all([
      api<Summary>(`/insights/summary?start=${m.start}&end=${m.end}&group_by=category`),
      api<Summary>(`/insights/summary?start=${year.start}&end=${m.end}&group_by=month`),
      api<Forecast>("/insights/forecast").catch(() => null),
      api<Budget[]>("/insights/budgets"),
      api<Subs>("/insights/subscriptions"),
      api<Anomalies>(`/insights/anomalies?since=${monthBounds(-1).start}`),
    ])
      .then(([month, trend, forecast, budgets, subs, anomalies]) =>
        setData({ month, trend, forecast, budgets, subs, anomalies }),
      )
      .catch((e) => setError(String(e.message ?? e)));
  }, []);

  if (error) return <p className="text-critical">{error}</p>;
  if (!data) return <p className="text-sm text-muted" role="status">Loading your dashboard…</p>;

  const over = data.budgets.filter((b) => Number(b.used_pct) >= 100);
  return (
    <div className="flex flex-col gap-6">
      <div className="flex items-baseline justify-between">
        <h1 className="text-xl font-semibold tracking-tight">This month</h1>
        <Link href="/chat" className="text-sm text-accent underline">
          Ask a question →
        </Link>
      </div>
      <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-4">
        <StatTile title="Spent so far" value={inr(data.month.total)} secondary={{ transactions: String(data.month.transaction_count) }} />
        <StatTile
          title="Projected month-end"
          value={data.forecast ? inr(data.forecast.projected_total) : "—"}
          secondary={data.forecast ? { range: `${inr(data.forecast.low)} – ${inr(data.forecast.high)}` } : undefined}
        />
        <StatTile title="Subscriptions / month" value={inr(data.subs.total_monthly_cost)} secondary={{ active: String(data.subs.subscriptions.length) }} />
        <StatTile
          title="Budgets over limit"
          value={`${over.length} of ${data.budgets.length}`}
          tone={over.length ? "critical" : "good"}
        />
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-border p-4">
          <BarChart
            title="Spending by category"
            bars={data.month.groups.map((g) => ({ label: g.key, value: Number(g.total) }))}
          />
        </section>
        <section className="rounded-xl border border-border p-4">
          <LineChart title="Monthly spending, last 12 months" points={data.trend.groups.map((g) => [g.key, Number(g.total)])} />
        </section>
      </div>
      <div className="grid gap-6 lg:grid-cols-2">
        <section className="rounded-xl border border-border p-4">
          <DataTable
            title="Budgets"
            columns={["category", "limit", "spent", "used %"]}
            rows={data.budgets.map((b) => [b.category, inr(b.limit), inr(b.spent), `${Math.round(Number(b.used_pct))}%`])}
          />
        </section>
        <section className="rounded-xl border border-border p-4">
          <DataTable
            title="Unusual transactions"
            columns={["date", "merchant", "amount", "why"]}
            rows={data.anomalies.anomalies.slice(0, 8).map((a) => [a.posted_at, a.merchant, inr(a.amount), a.reason])}
          />
        </section>
      </div>
    </div>
  );
}
