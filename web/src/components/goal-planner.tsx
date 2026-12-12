"use client";

import { Calculator, CalendarClock, Goal as GoalIcon, Link2, Pencil, PiggyBank, Repeat, Target } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { date } from "@/components/portfolio";
import { Alert, Badge, Button, Card, CardHeader, PageHeader, Progress, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

/** Goal planner (ADR-0022): what each goal needs every month, and whether the money set aside gets there. */

type Status = "reached" | "on_track" | "close" | "behind" | "overdue" | "no_date";
type LinkedFund = { isin: string; scheme_name: string; value: string; monthly_sip: string };
export type GoalPlan = {
  id: string;
  name: string;
  target_amount: string;
  target_date: string | null;
  saved_amount: string;
  funds_value: string;
  corpus: string;
  monthly_sip: string;
  inflation_pct: string;
  expected_return_pct: string;
  step_up_pct: string;
  months_left: number | null;
  target_future: string;
  projected: string;
  required_sip: string | null;
  extra_sip: string | null;
  progress_pct: string;
  funded_pct: string;
  status: Status;
  reach_date: string | null;
  linked_funds: LinkedFund[];
};
type Planner = {
  as_of: string;
  goals: GoalPlan[];
  total_required_sip: string;
  total_current_sip: string;
  total_extra_sip: string;
  unlinked_sips: { isin: string; scheme_name: string; amount: string }[];
  unlinked_value: string;
  notes: string[];
};
type Holding = { isin: string; scheme_name: string; current_value: string };
type Calc = {
  months: number;
  target_today: string;
  target_future: string;
  required_sip: string;
  required_sip_no_step_up: string;
  last_year_sip: string;
  total_invested: string;
  step_up_pct: string;
};

const STATUS: Record<Status, { label: string; tone: "good" | "warn" | "critical" | "neutral" | "brand" }> = {
  reached: { label: "funded", tone: "good" },
  on_track: { label: "on track", tone: "good" },
  close: { label: "close", tone: "warn" },
  behind: { label: "behind", tone: "critical" },
  overdue: { label: "date passed", tone: "critical" },
  no_date: { label: "no date", tone: "neutral" },
};

const fund = (n: string) => n.replace(/\s*\(synthetic\)/gi, "").replace(/\s*-\s*(Direct|Regular)(\s+Plan)?(\s*-\s*|\s+)Growth$/i, "");
const years = (months: number | null) => (months === null ? "" : months >= 24 ? `${Math.round(months / 12)} years` : `${months} months`);
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);

function ProgressTone(status: Status): "good" | "warn" | "critical" {
  return status === "on_track" || status === "reached" ? "good" : status === "close" || status === "no_date" ? "warn" : "critical";
}

function PlanForm({ g, holdings, owners, onDone, onCancel }: { g: GoalPlan; holdings: Holding[]; owners: Record<string, string>; onDone: () => void; onCancel: () => void }) {
  const [d, setD] = useState({
    target_amount: String(Number(g.target_amount)),
    target_date: g.target_date ?? "",
    saved_amount: String(Number(g.saved_amount)),
    inflation_pct: String(Number(g.inflation_pct)),
    expected_return_pct: String(Number(g.expected_return_pct)),
    step_up_pct: String(Number(g.step_up_pct)),
  });
  const [isins, setIsins] = useState<Set<string>>(new Set(g.linked_funds.map((f) => f.isin)));
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof d) => (e: React.ChangeEvent<HTMLInputElement>) => setD({ ...d, [k]: e.target.value });
  const toggle = (isin: string) => {
    const next = new Set(isins);
    if (next.has(isin)) next.delete(isin);
    else next.add(isin);
    setIsins(next);
  };
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await postJson(
        `/goals/${g.id}/plan`,
        {
          target_amount: Number(d.target_amount),
          target_date: d.target_date || null,
          saved_amount: Number(d.saved_amount || 0),
          inflation_pct: Number(d.inflation_pct),
          expected_return_pct: Number(d.expected_return_pct),
          step_up_pct: Number(d.step_up_pct || 0),
          isins: [...isins],
        },
        "PUT",
      );
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    }
  };
  const field = (k: keyof typeof d, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="flex flex-col gap-1 text-xs text-muted">
      {label}
      <input aria-label={label} className={inputClass} value={d[k]} onChange={set(k)} {...props} />
    </label>
  );
  return (
    <form onSubmit={save} aria-label={`Plan for ${g.name}`} className="mt-3 flex flex-col gap-3 rounded-xl border border-border p-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {field("target_amount", "Target in today's money (₹)", { type: "number", min: 1, required: true })}
        {field("target_date", "Target date", { type: "date" })}
        {field("saved_amount", "Saved outside funds (₹)", { type: "number", min: 0 })}
        {field("inflation_pct", "Inflation % a year", { type: "number", min: 0, max: 15, step: 0.5, required: true })}
        {field("expected_return_pct", "Expected return % a year", { type: "number", min: 0, max: 30, step: 0.5, required: true })}
        {field("step_up_pct", "Raise SIP every year by %", { type: "number", min: 0, max: 50, step: 1 })}
      </div>
      {holdings.length > 0 && (
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-xs text-muted">Funds set aside for this goal (a fund counts toward one goal)</legend>
          {holdings.map((h) => (
            <label key={h.isin} className="flex items-center justify-between gap-3 text-sm">
              <span className="flex items-center gap-2">
                <input type="checkbox" aria-label={fund(h.scheme_name)} checked={isins.has(h.isin)} onChange={() => toggle(h.isin)} />
                {fund(h.scheme_name)}
                {owners[h.isin] && owners[h.isin] !== g.name && <span className="text-xs text-muted">(now in {owners[h.isin]})</span>}
              </span>
              <span className="tabular text-xs text-muted">{inr(h.current_value)}</span>
            </label>
          ))}
        </fieldset>
      )}
      {error && <Alert tone="critical">{error}</Alert>}
      <div className="flex gap-2">
        <Button size="sm" type="submit">
          Save plan
        </Button>
        <Button size="sm" variant="ghost" type="button" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function GoalCard({ g, holdings, owners, reload }: { g: GoalPlan; holdings: Holding[]; owners: Record<string, string>; reload: () => void }) {
  const [editing, setEditing] = useState(false);
  const s = STATUS[g.status];
  const dated = g.target_date !== null;
  const progress = dated ? Number(g.progress_pct) : Number(g.funded_pct);
  return (
    <Card>
      <CardHeader
        title={g.name}
        subtitle={dated ? `${inr(g.target_amount)} today · ${inr(g.target_future)} by ${date(g.target_date)} (${years(g.months_left)})` : `${inr(g.target_amount)} · no target date`}
        icon={GoalIcon}
        action={
          <div className="flex items-center gap-2">
            <Badge tone={s.tone} className="whitespace-nowrap">{s.label}</Badge>
            {!editing && (
              <button type="button" onClick={() => setEditing(true)} className="rounded p-1 text-muted hover:bg-panel hover:text-foreground" aria-label={`Edit plan for ${g.name}`}>
                <Pencil className="h-3.5 w-3.5" aria-hidden />
              </button>
            )}
          </div>
        }
      />
      <div className="mb-1 flex items-baseline justify-between text-xs text-muted">
        <span>{dated ? `Projected ${inr(g.projected)} of ${inr(g.target_future)}` : `Set aside ${inr(g.corpus)} of ${inr(g.target_amount)}`}</span>
        <span className="tabular font-medium text-foreground">{progress}%</span>
      </div>
      <Progress value={progress} tone={ProgressTone(g.status)} />
      <dl className="mt-4 grid grid-cols-2 gap-x-4 gap-y-3 text-sm">
        <div>
          <dt className="text-xs text-muted">Set aside</dt>
          <dd className="tabular font-medium">{inr(g.corpus)}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">SIP now</dt>
          <dd className="tabular font-medium">{inr(g.monthly_sip)}/mo</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">SIP needed</dt>
          <dd className="tabular font-medium">{g.required_sip === null ? "—" : `${inr(g.required_sip)}/mo`}</dd>
        </div>
        <div>
          <dt className="text-xs text-muted">{g.extra_sip && Number(g.extra_sip) > 0 ? "Short by" : "Reached by"}</dt>
          <dd className={cx("tabular font-medium", g.extra_sip && Number(g.extra_sip) > 0 && "text-critical")}>
            {g.extra_sip && Number(g.extra_sip) > 0 ? `${inr(g.extra_sip)}/mo` : g.reach_date ? date(g.reach_date) : "—"}
          </dd>
        </div>
      </dl>
      <p className="mt-3 text-xs text-muted">
        Assumes {Number(g.expected_return_pct)}% a year return, {Number(g.inflation_pct)}% inflation
        {Number(g.step_up_pct) > 0 ? ` and SIPs raised ${Number(g.step_up_pct)}% every year` : ", SIPs kept flat"}.
        {g.reach_date && g.extra_sip && Number(g.extra_sip) > 0 ? ` At today's SIP you'd get there around ${date(g.reach_date)}.` : ""}
      </p>
      {g.linked_funds.length > 0 ? (
        <ul className="mt-3 flex flex-wrap gap-1.5">
          {g.linked_funds.map((f) => (
            <li key={f.isin}>
              <Badge tone="brand">
                <Link2 className="h-3 w-3" aria-hidden /> {fund(f.scheme_name)} · {inr(f.value)}
              </Badge>
            </li>
          ))}
        </ul>
      ) : (
        <p className="mt-3 text-xs text-muted">No funds linked: edit the plan to set funds aside for this goal.</p>
      )}
      {editing && (
        <PlanForm
          g={g}
          holdings={holdings}
          owners={owners}
          onDone={() => {
            setEditing(false);
            reload();
          }}
          onCancel={() => setEditing(false)}
        />
      )}
    </Card>
  );
}

function SipCalculator() {
  const [d, setD] = useState({ target_amount: "5000000", years: "15", current_savings: "0", inflation_pct: "6", expected_return_pct: "12", step_up_pct: "10" });
  const [res, setRes] = useState<Calc | null>(null);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof typeof d) => (e: React.ChangeEvent<HTMLInputElement>) => setD({ ...d, [k]: e.target.value });
  const run = async (e?: React.FormEvent) => {
    e?.preventDefault();
    try {
      setError(null);
      setRes(
        await postJson<Calc>("/goals/plan/calculate", {
          target_amount: Number(d.target_amount),
          years: Number(d.years),
          current_savings: Number(d.current_savings || 0),
          inflation_pct: Number(d.inflation_pct),
          expected_return_pct: Number(d.expected_return_pct),
          step_up_pct: Number(d.step_up_pct || 0),
        }),
      );
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not calculate");
    }
  };
  const field = (k: keyof typeof d, label: string, props: React.InputHTMLAttributes<HTMLInputElement> = {}) => (
    <label className="flex flex-col gap-1 text-xs text-muted">
      {label}
      <input aria-label={label} type="number" className={inputClass} value={d[k]} onChange={set(k)} {...props} />
    </label>
  );
  return (
    <Card>
      <CardHeader title="How much SIP do I need?" subtitle="For any amount, without saving a goal" icon={Calculator} />
      <form onSubmit={run} aria-label="SIP calculator" className="grid items-end gap-2 sm:grid-cols-3 lg:grid-cols-6">
        {field("target_amount", "Amount in today's money (₹)", { min: 1, required: true })}
        {field("years", "In years", { min: 1, max: 40, required: true })}
        {field("current_savings", "Already saved (₹)", { min: 0 })}
        {field("inflation_pct", "Inflation %", { min: 0, max: 15, step: 0.5 })}
        {field("expected_return_pct", "Expected return %", { min: 0, max: 30, step: 0.5 })}
        {field("step_up_pct", "Yearly step-up %", { min: 0, max: 50 })}
        <div className="sm:col-span-3 lg:col-span-6">
          <Button size="sm" type="submit">
            Calculate
          </Button>
        </div>
      </form>
      {error && (
        <div className="mt-3">
          <Alert tone="critical">{error}</Alert>
        </div>
      )}
      {res && (
        <div className="mt-4 rounded-xl bg-brand-soft/60 p-4 text-sm" aria-live="polite">
          <div className="text-xs text-muted">Start a monthly SIP of</div>
          <div className="text-2xl font-semibold tabular">{inr(res.required_sip)}</div>
          <p className="mt-1 text-xs text-muted">
            to have {inr(res.target_future)} in {years(res.months)} ({inr(res.target_today)} in today&apos;s money).
            {Number(res.step_up_pct) > 0
              ? ` Raised ${Number(res.step_up_pct)}% a year, it reaches ${inr(res.last_year_sip)} a month in the final year; a flat SIP would be ${inr(res.required_sip_no_step_up)}.`
              : ""}{" "}
            You&apos;d put in {inr(res.total_invested)} in all.
          </p>
        </div>
      )}
    </Card>
  );
}

export function GoalPlannerView() {
  const [p, setP] = useState<Planner | null>(null);
  const [holdings, setHoldings] = useState<Holding[]>([]);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      const [plan, portfolio] = await Promise.all([api<Planner>("/goals/plan"), api<{ holdings: Holding[] }>("/portfolio").catch(() => ({ holdings: [] }))]);
      setP(plan);
      setHoldings(portfolio.holdings);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load goals");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount
    void load();
  }, [load]);
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Goal planner"
        subtitle="What each goal needs every month, counting the funds and SIPs you set aside for it. Illustrations under the assumptions shown, not forecasts. Ask in chat: “am I on track for my goals?”"
        action={
          <Link href="/budgets" className="text-sm font-medium text-brand hover:underline">
            Add a goal →
          </Link>
        }
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!p && !error && <Skeleton className="h-40" />}
      {p && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Goals" value={String(p.goals.length)} icon={Target} secondary={{ "on track": String(p.goals.filter((g) => g.status === "on_track" || g.status === "reached").length) }} />
            <StatTile title="SIP needed a month" value={inr(p.total_required_sip)} icon={PiggyBank} />
            <StatTile title="SIP going in a month" value={inr(p.total_current_sip)} icon={Repeat} />
            <StatTile title="Short by a month" value={inr(p.total_extra_sip)} icon={CalendarClock} tone={Number(p.total_extra_sip) > 0 ? "critical" : "good"} />
          </div>
          {p.goals.length === 0 && (
            <Card>
              <p className="text-sm text-muted">
                No goals yet. <Link href="/budgets" className="font-medium text-brand hover:underline">Add one</Link>, then plan it here.
              </p>
            </Card>
          )}
          <div className="grid gap-4 lg:grid-cols-2">
            {p.goals.map((g) => (
              <GoalCard key={g.id} g={g} holdings={holdings} owners={Object.fromEntries(p.goals.flatMap((x) => x.linked_funds.map((f) => [f.isin, x.name])))} reload={() => void load()} />
            ))}
          </div>
          <SipCalculator />
          {p.unlinked_sips.length > 0 && (
              <Card>
                <CardHeader title="SIPs not linked to a goal" subtitle={`${inr(p.unlinked_value)} in funds not set aside for any goal`} icon={Repeat} />
                <ul className="divide-y divide-border text-sm">
                  {p.unlinked_sips.map((u) => (
                    <li key={u.isin} className="flex justify-between gap-3 py-2">
                      <span>{fund(u.scheme_name)}</span>
                      <span className="tabular">{inr(u.amount)}/mo</span>
                    </li>
                  ))}
                </ul>
              </Card>
          )}
          <ul className="-mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted">
            {p.notes.map((n) => (
              <li key={n}>{sentence(n)}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** Chat card for goal_plan_status. */
export function GoalPlanCard({ ui }: { ui: Record<string, unknown> }) {
  const goals = (ui.goals ?? []) as Omit<GoalPlan, "id" | "linked_funds">[];
  return (
    <div className="flex flex-col gap-3">
      {goals.map((g) => {
        const dated = g.target_date !== null;
        const progress = dated ? Number(g.progress_pct) : Number(g.funded_pct);
        return (
          <div key={g.name} className="rounded-xl border border-border p-3">
            <div className="mb-1.5 flex items-center justify-between gap-2 text-sm">
              <span className="font-medium">{g.name}</span>
              <Badge tone={STATUS[g.status].tone}>{STATUS[g.status].label}</Badge>
            </div>
            <Progress value={progress} tone={ProgressTone(g.status)} />
            <div className="mt-1.5 text-xs text-muted">
              {dated ? `${inr(g.projected)} projected of ${inr(g.target_future)} by ${date(g.target_date)}` : `${inr(g.corpus)} of ${inr(g.target_amount)}`}
              {g.required_sip !== null && ` · needs ${inr(g.required_sip)}/mo, ${inr(g.monthly_sip)}/mo going in`}
            </div>
          </div>
        );
      })}
      <Link href="/goals" className="text-xs font-medium text-brand hover:underline">
        Open goal planner →
      </Link>
    </div>
  );
}

/** Chat card for required_sip. */
export function SipCalcCard({ ui }: { ui: Record<string, unknown> }) {
  const n = (k: string) => (ui[k] as string | number | null | undefined) ?? 0;
  return (
    <div className="grid gap-4 sm:grid-cols-2">
      <StatTile title="Monthly SIP needed" value={inr(n("required_sip"))} icon={PiggyBank} secondary={Number(n("step_up_pct")) > 0 ? { "flat SIP": inr(n("required_sip_no_step_up")), "final year": inr(n("last_year_sip")) } : undefined} />
      <StatTile title="Target at the date" value={inr(n("target_future"))} icon={Target} secondary={{ "today's money": inr(n("target_today")), "put in": inr(n("total_invested")) }} />
    </div>
  );
}
