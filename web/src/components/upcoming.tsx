"use client";

import { CalendarClock, Landmark, ReceiptIndianRupee, Wallet } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { Alert, Badge, Card, CardHeader, PageHeader, Skeleton, cx } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

/** Upcoming payments (ADR-0024): SIPs, EMIs, bills, subscriptions and tax dates, by date. */

type Kind = "sip" | "emi" | "bill" | "subscription" | "insurance" | "tax";
type Due = {
  date: string;
  kind: Kind;
  name: string;
  amount: string | null;
  source: string;
  status: "upcoming" | "not_imported";
  detail: string | null;
};
export type Upcoming = {
  as_of: string;
  days: number;
  data_through: string | null;
  items: Due[];
  due_7d: string;
  due_window: string;
  not_imported_total: string;
  by_kind: { kind: Kind; label: string; total: string; count: number }[];
  weeks: { start: string; total: string; count: number }[];
  bank_balance: string | null;
  after_window: string | null;
  low_balance: boolean;
  notes: string[];
};

const KIND: Record<Kind, { label: string; tone: "brand" | "warn" | "neutral" | "good" | "critical" }> = {
  sip: { label: "SIP", tone: "good" },
  emi: { label: "EMI", tone: "critical" },
  bill: { label: "Bill", tone: "neutral" },
  subscription: { label: "Subscription", tone: "brand" },
  insurance: { label: "Insurance", tone: "warn" },
  tax: { label: "Tax date", tone: "warn" },
};
const WINDOWS = [7, 30, 60, 90];

const day = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { weekday: "short", day: "numeric", month: "short" });
const short = (iso: string) => new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short" });

function byDate(items: Due[]): [string, Due[]][] {
  const groups = new Map<string, Due[]>();
  for (const i of items) groups.set(i.date, [...(groups.get(i.date) ?? []), i]);
  return [...groups.entries()];
}

export function UpcomingView() {
  const [days, setDays] = useState(30);
  const [u, setU] = useState<Upcoming | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (d: number) => {
    try {
      setU(await api<Upcoming>(`/upcoming?days=${d}`));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load upcoming payments");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount and on window change
    void load(days);
  }, [load, days]);
  const missing = u?.items.filter((i) => i.status === "not_imported") ?? [];
  const ahead = u?.items.filter((i) => i.status === "upcoming") ?? [];
  const peak = Math.max(1, ...(u?.weeks.map((w) => Number(w.total)) ?? [1]));
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Upcoming payments"
        subtitle="SIPs, loan EMIs, rent and bills, subscriptions and tax dates, found in your transactions, portfolio and net worth. Ask in chat: “what's due this week?”"
        action={
          <div role="group" aria-label="Days ahead" className="flex gap-1">
            {WINDOWS.map((w) => (
              <button
                key={w}
                type="button"
                aria-pressed={w === days}
                onClick={() => setDays(w)}
                className={cx("rounded-lg px-2.5 py-1 text-xs font-medium", w === days ? "bg-brand text-white" : "bg-panel text-muted hover:text-fg")}
              >
                {w} days
              </button>
            ))}
          </div>
        }
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!u && !error && <Skeleton className="h-40" />}
      {u && (
        <>
          {u.low_balance && <Alert tone="warn">Your bank balance ({inr(u.bank_balance)}) is below the {inr(u.due_7d)} due in the next 7 days.</Alert>}
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Due in 7 days" value={inr(u.due_7d)} icon={CalendarClock} />
            <StatTile title={`Due in ${u.days} days`} value={inr(u.due_window)} icon={ReceiptIndianRupee} secondary={{ payments: String(ahead.filter((i) => i.amount !== null).length) }} />
            <StatTile title="Bank balance" value={u.bank_balance ? inr(u.bank_balance) : "—"} icon={Landmark} secondary={u.bank_balance ? undefined : { add: "a bank balance in net worth" }} />
            <StatTile
              title="Left after payments"
              value={u.after_window ? inr(u.after_window) : "—"}
              icon={Wallet}
              tone={u.after_window && Number(u.after_window) < 0 ? "critical" : undefined}
              secondary={u.after_window ? { income: "not counted" } : undefined}
            />
          </div>
          <div className="grid gap-4 lg:grid-cols-3">
            <Card className="lg:col-span-2">
              <CardHeader title="By date" subtitle={`Next ${u.days} days from ${short(u.as_of)}`} icon={CalendarClock} />
              {ahead.length === 0 ? (
                <p className="text-sm text-muted">Nothing recurring is due in this window.</p>
              ) : (
                <ol className="flex flex-col gap-4" aria-label="Upcoming payments">
                  {byDate(ahead).map(([date, items]) => (
                    <li key={date}>
                      <div className="mb-1 text-xs font-semibold text-muted">{day(date)}</div>
                      <ul className="flex flex-col divide-y divide-border rounded-xl border border-border">
                        {items.map((i) => (
                          <li key={`${i.kind}-${i.name}`} className="flex items-center justify-between gap-3 px-3 py-2 text-sm">
                            <div className="min-w-0">
                              <div className="flex items-center gap-2">
                                <Badge tone={KIND[i.kind].tone}>{KIND[i.kind].label}</Badge>
                                <span className="truncate">{i.name}</span>
                              </div>
                              {i.detail && <p className="mt-0.5 text-xs text-muted">{i.detail}</p>}
                            </div>
                            <span className="whitespace-nowrap font-medium tabular-nums">{i.amount ? inr(i.amount) : ""}</span>
                          </li>
                        ))}
                      </ul>
                    </li>
                  ))}
                </ol>
              )}
            </Card>
            <div className="flex flex-col gap-4">
              <Card>
                <CardHeader title="By type" icon={ReceiptIndianRupee} />
                <ul className="flex flex-col gap-2 text-sm" aria-label="Totals by type">
                  {u.by_kind.map((k) => (
                    <li key={k.kind} className="flex justify-between">
                      <span>
                        {k.label} <span className="text-xs text-muted">×{k.count}</span>
                      </span>
                      <span className="font-medium tabular-nums">{inr(k.total)}</span>
                    </li>
                  ))}
                </ul>
              </Card>
              <Card>
                <CardHeader title="By week" icon={CalendarClock} />
                <ul className="flex flex-col gap-2 text-xs" aria-label="Totals by week">
                  {u.weeks.map((w) => (
                    <li key={w.start}>
                      <div className="flex justify-between">
                        <span className="text-muted">from {short(w.start)}</span>
                        <span className="font-medium tabular-nums">{inr(w.total)}</span>
                      </div>
                      <div className="mt-1 h-1.5 rounded-full bg-panel">
                        <div className="h-1.5 rounded-full bg-brand" style={{ width: `${(Number(w.total) / peak) * 100}%` }} />
                      </div>
                    </li>
                  ))}
                </ul>
              </Card>
            </div>
          </div>
          {missing.length > 0 && (
            <Card>
              <CardHeader
                title="Not imported yet"
                subtitle={`Expected after your last import${u.data_through ? ` (${short(u.data_through)})` : ""}: ${inr(u.not_imported_total)}. These may already be paid; import a fresh statement to check.`}
                icon={CalendarClock}
              />
              <ul className="flex flex-col gap-1 text-sm" aria-label="Not imported yet">
                {missing.map((i) => (
                  <li key={`${i.date}-${i.name}`} className="flex justify-between gap-3 text-muted">
                    <span>
                      {short(i.date)} · {i.name}
                    </span>
                    <span className="tabular-nums">{i.amount ? inr(i.amount) : ""}</span>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          {u.notes.length > 0 && (
            <ul className="flex flex-col gap-1 text-xs text-muted">
              {u.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export function UpcomingCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Upcoming>;
  const items = ((ui.items ?? []) as Due[]).filter((i) => i.status === "upcoming");
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title={`Due in ${s.days ?? 30} days`} value={inr(s.due_window ?? "0")} icon={ReceiptIndianRupee} tone={s.low_balance ? "critical" : undefined} />
        {(s.days ?? 30) > 7 ? (
          <StatTile title="Due in 7 days" value={inr(s.due_7d ?? "0")} icon={CalendarClock} />
        ) : (
          s.after_window && <StatTile title="Left after payments" value={inr(s.after_window)} icon={Wallet} secondary={{ income: "not counted" }} />
        )}
      </div>
      {items.length > 0 && (
        <ul className="flex flex-col gap-1 text-xs">
          {items.slice(0, 6).map((i) => (
            <li key={`${i.date}-${i.name}`} className="flex justify-between gap-3">
              <span className="truncate">
                {short(i.date)} · {i.name}
              </span>
              <span className="tabular-nums text-muted">{i.amount ? inr(i.amount) : KIND[i.kind].label}</span>
            </li>
          ))}
        </ul>
      )}
      <Link href="/upcoming" className="text-xs font-medium text-brand hover:underline">
        See all upcoming payments →
      </Link>
    </div>
  );
}
