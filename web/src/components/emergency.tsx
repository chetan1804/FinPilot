"use client";

import { CalendarRange, Landmark, LifeBuoy, Target } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { big } from "@/components/retirement";
import { Alert, Badge, Card, CardHeader, PageHeader, Progress, Skeleton, cx } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

/** Emergency fund check (ADR-0026): months of spending and EMIs that reachable money covers. */

type Tier = "instant" | "days" | "fd";
type Status = "enough" | "partial" | "low" | "no_spending";
export type Emergency = {
  as_of: string;
  status: Status;
  monthly_expenses: string;
  monthly_emis: string;
  monthly_need: string;
  target_months: number;
  target_source: "default" | "dependents" | "chosen";
  target: string;
  have: string;
  months_covered: string | null;
  gap: string;
  surplus: string;
  tiers: { tier: Tier; label: string; value: string }[];
  sources: { tier: Tier; name: string; value: string }[];
  not_counted: string;
  notes: string[];
};

const STATUS: Record<Status, { label: string; tone: "good" | "warn" | "critical" | "neutral" }> = {
  enough: { label: "Enough", tone: "good" },
  partial: { label: "Building", tone: "warn" },
  low: { label: "Low", tone: "critical" },
  no_spending: { label: "No spending yet", tone: "neutral" },
};
const TARGETS = [3, 6, 9, 12];

export function EmergencyView() {
  const [months, setMonths] = useState<number | null>(null);
  const [e, setE] = useState<Emergency | null>(null);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (m: number | null) => {
    try {
      setE(await api<Emergency>(m ? `/emergency-fund?months=${m}` : "/emergency-fund"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the emergency fund check");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount and on change
    void load(months);
  }, [load, months]);
  const target = months ?? e?.target_months;
  const st = e ? STATUS[e.status] : null;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Emergency fund"
        subtitle="How many months of spending and loan EMIs the money you can reach within a few days would cover. Ask in chat: “how long would my emergency fund last?”"
        action={
          <div role="group" aria-label="Target months" className="flex gap-1">
            {TARGETS.map((m) => (
              <button
                key={m}
                type="button"
                aria-pressed={m === target}
                onClick={() => setMonths(m)}
                className={cx("rounded-lg px-2.5 py-1 text-xs font-medium", m === target ? "bg-brand text-white" : "bg-panel text-muted hover:text-fg")}
              >
                {m} months
              </button>
            ))}
          </div>
        }
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!e && !error && <Skeleton className="h-40" />}
      {e && st && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Months covered" value={e.months_covered ?? "—"} icon={CalendarRange} secondary={{ target: `${e.target_months} months` }} tone={e.status === "low" ? "critical" : e.status === "enough" ? "good" : undefined} />
            <StatTile title="You can reach" value={big(e.have)} icon={LifeBuoy} secondary={{ "within": "a few days" }} />
            <StatTile title="Needed a month" value={inr(e.monthly_need)} icon={Landmark} secondary={{ spending: inr(e.monthly_expenses), EMIs: inr(e.monthly_emis) }} />
            <StatTile title={e.status === "enough" ? "Above target" : "Short of target"} value={inr(e.status === "enough" ? e.surplus : e.gap)} icon={Target} secondary={{ target: big(e.target) }} tone={e.status === "enough" ? "good" : e.status === "low" ? "critical" : undefined} />
          </div>
          <Card>
            <CardHeader
              title="Where the money is"
              subtitle={e.target_source === "dependents" ? "Target: 9 months, because someone relies on your income" : e.target_source === "chosen" ? `Target: ${e.target_months} months, as you chose` : "Target: 6 months"}
              icon={LifeBuoy}
              action={<Badge tone={st.tone}>{st.label}</Badge>}
            />
            {e.status !== "no_spending" && (
              <div className="mb-4">
                <Progress value={Math.min(100, (Number(e.have) / Math.max(1, Number(e.target))) * 100)} tone={st.tone === "neutral" ? "good" : st.tone} />
              </div>
            )}
            <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm" aria-label="Reachable money by how fast">
              {e.tiers.map((t) => (
                <div key={t.tier} className="contents">
                  <dt className="text-muted">{t.label}</dt>
                  <dd className="text-right tabular-nums">{inr(t.value)}</dd>
                </div>
              ))}
              <dt className="font-medium">Total you can reach</dt>
              <dd className="text-right font-medium tabular-nums">{inr(e.have)}</dd>
              <dt className="text-muted">Not counted (equity, stocks, gold, PPF, EPF, NPS, goal funds)</dt>
              <dd className="text-right tabular-nums text-muted">{inr(e.not_counted)}</dd>
            </dl>
            {e.sources.length > 0 && (
              <ul className="mt-4 flex flex-col divide-y divide-border text-sm" aria-label="Counted accounts">
                {e.sources.map((s) => (
                  <li key={`${s.tier}-${s.name}`} className="flex justify-between gap-3 py-1.5">
                    <span className="truncate">{s.name}</span>
                    <span className="tabular-nums">{inr(s.value)}</span>
                  </li>
                ))}
              </ul>
            )}
            <p className="mt-3 text-xs text-muted">
              Bank balances and FDs come from your <Link href="/net-worth" className="text-brand hover:underline">net worth</Link>; liquid and short-term debt funds from your portfolio.
            </p>
          </Card>
          {e.notes.length > 0 && (
            <ul className="flex flex-col gap-1 text-xs text-muted">
              {e.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export function EmergencyCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Emergency>;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Months covered" value={s.months_covered ?? "—"} icon={CalendarRange} secondary={s.target_months ? { target: `${s.target_months} months` } : undefined} tone={s.status === "low" ? "critical" : s.status === "enough" ? "good" : undefined} />
        <StatTile title="You can reach" value={big(s.have)} icon={LifeBuoy} secondary={s.monthly_need ? { "a month": inr(s.monthly_need) } : undefined} />
      </div>
      <Link href="/emergency-fund" className="text-xs font-medium text-brand hover:underline">
        Open emergency fund →
      </Link>
    </div>
  );
}
