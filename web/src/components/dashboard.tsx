"use client";

import {
  ArrowRight,
  CalendarClock,
  ChartColumn,
  Repeat,
  Sparkles,
  Target,
  TrendingUp,
  TriangleAlert,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { LineChart, StatTile } from "@/components/charts";
import { Badge, Card, CardHeader, EmptyState, Progress, Skeleton, buttonClass } from "@/components/ui";
import { api, inr } from "@/lib/api";

type Group = { key: string; total: string; share_pct: string };
type Summary = { total: string; transaction_count: number; groups: Group[] };
type Forecast = { projected_total: string; spent_to_date: string; low: string; high: string; budget: string | null };
type Budget = { category: string; limit: string; spent: string; used_pct: string; projected_over: string | null };
type Subs = { total_monthly_cost: string; subscriptions: { merchant: string; monthly_cost: string; next_expected: string | null }[] };
type Anomalies = { anomalies: { posted_at: string; merchant: string; amount: string; reason: string }[] };
type Me = { display_name: string };

const PROMPTS = [
  "Why was last month so expensive?",
  "Was I charged twice for anything?",
  "How much do I spend on food delivery?",
];

function monthBounds(offset = 0) {
  const d = new Date();
  const start = new Date(d.getFullYear(), d.getMonth() + offset, 1);
  const end = new Date(d.getFullYear(), d.getMonth() + offset + 1, 0);
  const iso = (x: Date) => `${x.getFullYear()}-${String(x.getMonth() + 1).padStart(2, "0")}-${String(x.getDate()).padStart(2, "0")}`;
  return { start: iso(start), end: iso(end) };
}

function greeting() {
  const h = new Date().getHours();
  return h < 12 ? "Good morning" : h < 17 ? "Good afternoon" : "Good evening";
}

function DashboardSkeleton() {
  return (
    <div className="flex flex-col gap-6" role="status" aria-label="Loading your dashboard">
      <Skeleton className="h-8 w-64" />
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28 rounded-2xl" />
        ))}
      </div>
      <div className="grid gap-6 lg:grid-cols-5">
        <Skeleton className="h-80 rounded-2xl lg:col-span-3" />
        <Skeleton className="h-80 rounded-2xl lg:col-span-2" />
      </div>
    </div>
  );
}

/** Category share as labelled HTML bars: legible at any card width, unlike a scaled SVG. */
function CategoryBars({ groups }: { groups: Group[] }) {
  const max = Math.max(...groups.map((g) => Number(g.total)), 1);
  return (
    <ul className="flex flex-col gap-3" aria-label="Spending by category">
      {groups.map((g) => (
        <li key={g.key}>
          <div className="mb-1 flex items-baseline justify-between gap-2 text-sm">
            <span className="truncate">{g.key}</span>
            <span className="shrink-0 tabular">
              {inr(g.total)} <span className="text-xs text-muted">{Math.round(Number(g.share_pct))}%</span>
            </span>
          </div>
          <div className="h-2 overflow-hidden rounded-full bg-panel">
            <div
              className="h-full rounded-full bg-[var(--series-1)]"
              style={{ width: `${(Number(g.total) / max) * 100}%` }}
            />
          </div>
        </li>
      ))}
    </ul>
  );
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
  const [name, setName] = useState<string | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    const m = monthBounds(0);
    const year = monthBounds(-11);
    api<Me>("/auth/me")
      .then((me) => setName(me.display_name.split(" ")[0]))
      .catch(() => undefined);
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

  if (error) return <p className="rounded-lg bg-critical-soft px-3 py-2 text-sm text-critical">{error}</p>;
  if (!data) return <DashboardSkeleton />;

  const over = data.budgets.filter((b) => Number(b.used_pct) >= 100);
  const monthName = new Date().toLocaleString("en-IN", { month: "long", year: "numeric" });
  const top = data.month.groups[0];

  return (
    <div className="rise flex flex-col gap-6">
      <div className="flex flex-wrap items-end justify-between gap-3">
        <div>
          <p className="text-sm text-muted">{monthName}</p>
          <h1 className="text-2xl font-semibold tracking-tight">
            {greeting()}
            {name ? `, ${name}` : ""}
          </h1>
        </div>
        <Link href="/chat" className={buttonClass("primary")}>
          <Sparkles className="h-4 w-4" aria-hidden />
          Ask a question
        </Link>
      </div>

      <div className="grid grid-cols-2 gap-3 sm:gap-4 lg:grid-cols-4">
        <StatTile
          title="Spent this month"
          icon={Wallet}
          value={inr(data.month.total)}
          secondary={{ transactions: String(data.month.transaction_count) }}
        />
        <StatTile
          title="Projected month-end"
          icon={TrendingUp}
          value={data.forecast ? inr(data.forecast.projected_total) : "—"}
          secondary={data.forecast ? { range: `${inr(data.forecast.low)} – ${inr(data.forecast.high)}` } : undefined}
        />
        <StatTile
          title="Subscriptions / month"
          icon={Repeat}
          value={inr(data.subs.total_monthly_cost)}
          secondary={{ active: String(data.subs.subscriptions.length) }}
        />
        <StatTile
          title="Budgets over limit"
          icon={Target}
          value={`${over.length} of ${data.budgets.length}`}
          tone={over.length ? "critical" : "good"}
        />
      </div>

      <Card className="flex flex-col gap-3 border-brand/20 bg-brand-soft/60 sm:flex-row sm:items-center">
        <span className="w-fit rounded-xl bg-brand p-2 text-brand-fg">
          <Sparkles className="h-5 w-5" aria-hidden />
        </span>
        <div className="flex-1">
          <p className="text-sm font-medium">
            {top
              ? `${top.key} is your biggest category this month at ${inr(top.total)} (${Math.round(Number(top.share_pct))}% of spending).`
              : "No spending recorded this month yet."}
          </p>
          <div className="mt-2 flex flex-wrap gap-2">
            {PROMPTS.map((p) => (
              <Link
                key={p}
                href={`/chat?q=${encodeURIComponent(p)}`}
                className="rounded-full border border-border bg-card px-3 py-1 text-xs hover:border-brand hover:text-brand"
              >
                {p}
              </Link>
            ))}
          </div>
        </div>
      </Card>

      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader title="Monthly spending" subtitle="Last 12 months" icon={ChartColumn} />
          <LineChart points={data.trend.groups.map((g) => [g.key, Number(g.total)])} title="Monthly spending, last 12 months" hideTitle />
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Where it went" subtitle="This month, by category" icon={Wallet} />
          {data.month.groups.length ? (
            <CategoryBars groups={data.month.groups.slice(0, 7)} />
          ) : (
            <EmptyState icon={Wallet} title="Nothing spent yet this month" />
          )}
        </Card>
      </div>

      <div className="grid gap-6 lg:grid-cols-3">
        <Card>
          <CardHeader
            title="Budgets"
            icon={Target}
            action={
              <Link href="/budgets" className="inline-flex items-center gap-1 text-xs font-medium text-brand hover:underline">
                Manage <ArrowRight className="h-3 w-3" aria-hidden />
              </Link>
            }
          />
          {data.budgets.length ? (
            <ul className="flex flex-col gap-4">
              {data.budgets.slice(0, 5).map((b) => (
                <li key={b.category}>
                  <div className="mb-1.5 flex items-baseline justify-between gap-2 text-sm">
                    <span className="truncate font-medium">{b.category}</span>
                    <span className="shrink-0 text-xs text-muted tabular">
                      {inr(b.spent)} / {inr(b.limit)}
                    </span>
                  </div>
                  <Progress value={Number(b.used_pct)} />
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={Target} title="No budgets yet">
              Ask in chat: “Set a dining budget of 6000”.
            </EmptyState>
          )}
        </Card>

        <Card>
          <CardHeader title="Subscriptions" subtitle={`${inr(data.subs.total_monthly_cost)} every month`} icon={Repeat} />
          {data.subs.subscriptions.length ? (
            <ul className="flex flex-col divide-y divide-border">
              {data.subs.subscriptions.slice(0, 6).map((s) => (
                <li key={s.merchant} className="flex items-center justify-between gap-2 py-2 text-sm">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{s.merchant}</span>
                    {s.next_expected && (
                      <span className="flex items-center gap-1 text-xs text-muted">
                        <CalendarClock className="h-3 w-3" aria-hidden /> next {s.next_expected}
                      </span>
                    )}
                  </span>
                  <span className="shrink-0 tabular">{inr(s.monthly_cost)}</span>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={Repeat} title="No recurring payments found" />
          )}
        </Card>

        <Card>
          <CardHeader title="Unusual activity" subtitle="Since last month" icon={TriangleAlert} />
          {data.anomalies.anomalies.length ? (
            <ul className="flex flex-col divide-y divide-border">
              {data.anomalies.anomalies.slice(0, 6).map((a, i) => (
                <li key={i} className="flex items-start justify-between gap-2 py-2 text-sm">
                  <span className="min-w-0">
                    <span className="block truncate font-medium">{a.merchant}</span>
                    <span className="text-xs text-muted">
                      {a.posted_at} · {a.reason}
                    </span>
                  </span>
                  <Badge tone="warn" className="shrink-0 tabular">
                    {inr(Math.abs(Number(a.amount)))}
                  </Badge>
                </li>
              ))}
            </ul>
          ) : (
            <EmptyState icon={TriangleAlert} title="Nothing unusual" />
          )}
        </Card>
      </div>
    </div>
  );
}
