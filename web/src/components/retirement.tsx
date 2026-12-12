"use client";

import { Hourglass, Pencil, PiggyBank, Sunset, Target, Wallet } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { Alert, Badge, Button, Card, CardHeader, PageHeader, Progress, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

/** Retirement planner (ADR-0023): the corpus a retirement needs and whether savings get there. */

type Status = "reached" | "on_track" | "close" | "behind" | "retired" | "not_set_up";
type Plan = {
  birth_year: number;
  retire_age: number;
  life_expectancy: number;
  monthly_expenses: string | null;
  inflation_pct: string;
  pre_return_pct: string;
  post_return_pct: string;
  step_up_pct: string;
  monthly_contribution: string;
  isins: string[];
};
type Source = { kind: "epf" | "ppf" | "nps" | "fund"; name: string; value: string; rate_pct: string };
type Option = { retire_age: number; corpus_needed: string; projected: string; required_sip: string; status: Status };
export type Retirement = {
  as_of: string;
  status: Status;
  age: number | null;
  retire_age: number | null;
  life_expectancy: number | null;
  years_to_retire: number | null;
  monthly_expenses: string | null;
  expenses_source: "entered" | "spending" | "none";
  expenses_at_retirement: string | null;
  corpus_needed: string | null;
  corpus_today: string;
  corpus_future: string | null;
  monthly_sip: string;
  projected: string | null;
  required_sip: string | null;
  extra_sip: string | null;
  progress_pct: string | null;
  lasts_until_age: string | null;
  inflation_pct: string | null;
  pre_return_pct: string | null;
  post_return_pct: string | null;
  step_up_pct: string | null;
  sources: Source[];
  options: Option[];
  plan: Plan | null;
  notes: string[];
};
type Holding = { isin: string; scheme_name: string; current_value: string };

const STATUS: Record<Status, { label: string; tone: "good" | "warn" | "critical" | "neutral" }> = {
  reached: { label: "covered", tone: "good" },
  on_track: { label: "on track", tone: "good" },
  close: { label: "close", tone: "warn" },
  behind: { label: "behind", tone: "critical" },
  retired: { label: "at retirement age", tone: "neutral" },
  not_set_up: { label: "not set up", tone: "neutral" },
};
const KIND: Record<Source["kind"], string> = { epf: "EPF", ppf: "PPF", nps: "NPS", fund: "Fund" };
const fund = (n: string) => n.replace(/\s*\(synthetic\)/gi, "").replace(/\s*-\s*(Direct|Regular)(\s+Plan)?(\s*-\s*|\s+)Growth$/i, "");
const num = (v: string | null | undefined) => (v === null || v === undefined ? "" : String(Number(v)));
/** Big rupee figures for tiles: ₹9.60 Cr, ₹12.90 L. Exact figures stay in the text below. */
export const big = (v: string | number | null | undefined) => {
  const n = Number(v ?? 0);
  if (Math.abs(n) >= 1e7) return `₹${(n / 1e7).toFixed(2)} Cr`;
  if (Math.abs(n) >= 1e5) return `₹${(n / 1e5).toFixed(2)} L`;
  return inr(n);
};
const sentence = (s: string) => s.charAt(0).toUpperCase() + s.slice(1);
const tone = (s: Status): "good" | "warn" | "critical" => (s === "on_track" || s === "reached" ? "good" : s === "close" ? "warn" : "critical");

function PlanForm({ plan, holdings, taken, onDone, onCancel }: { plan: Plan | null; holdings: Holding[]; taken: Set<string>; onDone: () => void; onCancel?: () => void }) {
  const [d, setD] = useState({
    birth_year: plan ? String(plan.birth_year) : "",
    retire_age: String(plan?.retire_age ?? 60),
    life_expectancy: String(plan?.life_expectancy ?? 85),
    monthly_expenses: plan?.monthly_expenses ? num(plan.monthly_expenses) : "",
    inflation_pct: num(plan?.inflation_pct ?? "6"),
    pre_return_pct: num(plan?.pre_return_pct ?? "12"),
    post_return_pct: num(plan?.post_return_pct ?? "7"),
    step_up_pct: num(plan?.step_up_pct ?? "0"),
    monthly_contribution: num(plan?.monthly_contribution ?? "0"),
  });
  const [isins, setIsins] = useState<Set<string>>(new Set(plan?.isins ?? []));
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
        "/retirement",
        {
          birth_year: Number(d.birth_year),
          retire_age: Number(d.retire_age),
          life_expectancy: Number(d.life_expectancy),
          monthly_expenses: d.monthly_expenses ? Number(d.monthly_expenses) : null,
          inflation_pct: Number(d.inflation_pct),
          pre_return_pct: Number(d.pre_return_pct),
          post_return_pct: Number(d.post_return_pct),
          step_up_pct: Number(d.step_up_pct || 0),
          monthly_contribution: Number(d.monthly_contribution || 0),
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
      <input aria-label={label} type="number" className={inputClass} value={d[k]} onChange={set(k)} {...props} />
    </label>
  );
  const free = holdings.filter((h) => !taken.has(h.isin));
  return (
    <form onSubmit={save} aria-label="Retirement plan" className="flex flex-col gap-3">
      <div className="grid gap-2 sm:grid-cols-3">
        {field("birth_year", "Year you were born", { min: 1920, max: 2015, required: true })}
        {field("retire_age", "Retire at age", { min: 30, max: 80, required: true })}
        {field("life_expectancy", "Plan until age", { min: 31, max: 105, required: true })}
        {field("monthly_expenses", "Monthly living costs today (₹)", { min: 0, placeholder: "From your spending" })}
        {field("monthly_contribution", "Monthly EPF/NPS contribution (₹)", { min: 0 })}
        {field("step_up_pct", "Raise SIPs every year by %", { min: 0, max: 50 })}
        {field("inflation_pct", "Inflation %", { min: 0, max: 15, step: 0.5, required: true })}
        {field("pre_return_pct", "Return before retiring %", { min: 0, max: 30, step: 0.5, required: true })}
        {field("post_return_pct", "Return after retiring %", { min: 0, max: 20, step: 0.5, required: true })}
      </div>
      {free.length > 0 && (
        <fieldset className="flex flex-col gap-1.5">
          <legend className="mb-1 text-xs text-muted">Funds for retirement (funds set aside for a goal aren&apos;t listed)</legend>
          {free.map((h) => (
            <label key={h.isin} className="flex items-center justify-between gap-3 text-sm">
              <span className="flex items-center gap-2">
                <input type="checkbox" aria-label={fund(h.scheme_name)} checked={isins.has(h.isin)} onChange={() => toggle(h.isin)} />
                {fund(h.scheme_name)}
              </span>
              <span className="tabular text-xs text-muted">{inr(h.current_value)}</span>
            </label>
          ))}
        </fieldset>
      )}
      <p className="text-xs text-muted">
        EPF, PPF and NPS are counted from your <Link href="/net-worth" className="text-brand hover:underline">net worth</Link>.
      </p>
      {error && <Alert tone="critical">{error}</Alert>}
      <div className="flex gap-2">
        <Button size="sm" type="submit">
          Save plan
        </Button>
        {onCancel && (
          <Button size="sm" variant="ghost" type="button" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

export function RetirementView() {
  const [st, setSt] = useState<Retirement | null>(null);
  const [holdings, setHoldings] = useState<Holding[]>([]);
  const [taken, setTaken] = useState<Set<string>>(new Set());
  const [tryAge, setTryAge] = useState<number | null>(null);
  const [editing, setEditing] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const load = useCallback(async (age: number | null) => {
    try {
      const [r, portfolio, goals] = await Promise.all([
        api<Retirement>(age ? `/retirement?retire_age=${age}` : "/retirement"),
        api<{ holdings: Holding[] }>("/portfolio").catch(() => ({ holdings: [] })),
        api<{ goals: { linked_funds: { isin: string }[] }[] }>("/goals/plan").catch(() => ({ goals: [] })),
      ]);
      setSt(r);
      setHoldings(portfolio.holdings);
      setTaken(new Set(goals.goals.flatMap((g) => g.linked_funds.map((f) => f.isin))));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the retirement plan");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount and on age change
    void load(tryAge);
  }, [load, tryAge]);
  const done = () => {
    setEditing(false);
    setTryAge(null);
    void load(null);
  };
  const saved = st?.plan?.retire_age ?? null;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Retirement planner"
        subtitle="How much you need to retire, counting your EPF, PPF, NPS and the funds you set aside. Illustrations under the assumptions shown, not forecasts. Ask in chat: “can I retire at 55?”"
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!st && !error && <Skeleton className="h-40" />}
      {st?.status === "not_set_up" && (
        <Card>
          <CardHeader
            title="Set up your retirement plan"
            subtitle={st.monthly_expenses ? `You spend about ${inr(st.monthly_expenses)} a month (last 6 months, without EMIs). Leave living costs empty to use that.` : "Enter your monthly living costs."}
            icon={Sunset}
          />
          <PlanForm plan={null} holdings={holdings} taken={taken} onDone={done} />
        </Card>
      )}
      {st && st.status !== "not_set_up" && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Corpus needed" value={big(st.corpus_needed)} icon={Target} secondary={{ "at age": String(st.retire_age) }} />
            <StatTile title="Projected" value={big(st.projected)} icon={Wallet} secondary={{ "of target": `${num(st.progress_pct)}%` }} />
            <StatTile title="SIP needed a month" value={inr(st.required_sip)} icon={PiggyBank} secondary={{ "going in": inr(st.monthly_sip) }} tone={Number(st.extra_sip) > 0 ? "critical" : "good"} />
            <StatTile title="Money lasts to" value={st.lasts_until_age ? `age ${Math.round(Number(st.lasts_until_age))}` : "past 100"} icon={Hourglass} secondary={{ "plan until": String(st.life_expectancy) }} />
          </div>
          <Card>
            <CardHeader
              title={`Retiring at ${st.retire_age}${tryAge && tryAge !== saved ? " (trying, not saved)" : ""}`}
              subtitle={`In ${st.years_to_retire} years · ${inr(st.expenses_at_retirement)} a month then (${inr(st.monthly_expenses)} today)`}
              icon={Sunset}
              action={
                <div className="flex items-center gap-2">
                  <Badge tone={STATUS[st.status].tone} className="whitespace-nowrap">
                    {STATUS[st.status].label}
                  </Badge>
                  {!editing && (
                    <button type="button" onClick={() => setEditing(true)} className="rounded p-1 text-muted hover:bg-panel hover:text-foreground" aria-label="Edit retirement plan">
                      <Pencil className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  )}
                </div>
              }
            />
            <div className="mb-1 flex justify-between text-xs text-muted">
              <span>
                Projected {inr(st.projected)} of {inr(st.corpus_needed)}
              </span>
              <span className="tabular font-medium text-foreground">{num(st.progress_pct)}%</span>
            </div>
            <Progress value={Number(st.progress_pct)} tone={tone(st.status)} />
            {Number(st.extra_sip) > 0 && (
              <p className="mt-3 text-sm">
                Reaching it needs <span className="font-medium tabular">{inr(st.required_sip)}</span> a month in all,{" "}
                <span className="font-medium tabular text-critical">{inr(st.extra_sip)} more</span> than the {inr(st.monthly_sip)} going in now.
              </p>
            )}
            {st.options.length > 1 && (
              <div className="mt-4">
                <div className="mb-2 text-xs text-muted">Try another age</div>
                <div className="grid gap-2 sm:grid-cols-3" role="group" aria-label="Retirement age">
                  {st.options.map((o) => (
                    <button
                      key={o.retire_age}
                      type="button"
                      onClick={() => setTryAge(o.retire_age === saved ? null : o.retire_age)}
                      aria-pressed={o.retire_age === st.retire_age}
                      className={cx("rounded-xl border p-3 text-left text-sm transition-colors", o.retire_age === st.retire_age ? "border-brand bg-brand-soft/60" : "border-border hover:bg-panel")}
                    >
                      <div className="flex items-center justify-between">
                        <span className="font-medium">Retire at {o.retire_age}</span>
                        <Badge tone={STATUS[o.status].tone}>{STATUS[o.status].label}</Badge>
                      </div>
                      <div className="mt-1 text-xs text-muted">
                        Needs {inr(o.corpus_needed)} · SIP {inr(o.required_sip)}/mo
                      </div>
                    </button>
                  ))}
                </div>
              </div>
            )}
            <p className="mt-4 text-xs text-muted">
              Assumes {num(st.inflation_pct)}% inflation, {num(st.pre_return_pct)}% a year before retiring and {num(st.post_return_pct)}% after
              {Number(st.step_up_pct) > 0 ? `, SIPs raised ${num(st.step_up_pct)}% every year` : ""}. Living costs{" "}
              {st.expenses_source === "spending" ? "are your average spending over the last 6 months, without EMIs" : "as entered"}.
            </p>
            {editing && st.plan && (
              <div className="mt-4 rounded-xl border border-border p-3">
                <PlanForm plan={st.plan} holdings={holdings} taken={taken} onDone={done} onCancel={() => setEditing(false)} />
              </div>
            )}
          </Card>
          <Card>
            <CardHeader title="What counts toward it" subtitle={`${inr(st.corpus_today)} today, growing to ${inr(st.corpus_future)} by retirement`} icon={Wallet} />
            {st.sources.length === 0 ? (
              <p className="text-sm text-muted">Nothing yet: add EPF, PPF or NPS in net worth, or mark funds for retirement.</p>
            ) : (
              <ul className="divide-y divide-border text-sm">
                {st.sources.map((s) => (
                  <li key={`${s.kind}-${s.name}`} className="flex items-center justify-between gap-3 py-2">
                    <span className="flex items-center gap-2">
                      <Badge tone="brand">{KIND[s.kind]}</Badge>
                      {s.kind === "fund" ? fund(s.name) : s.name}
                      <span className="text-xs text-muted">grows at {num(s.rate_pct)}%</span>
                    </span>
                    <span className="tabular">{inr(s.value)}</span>
                  </li>
                ))}
              </ul>
            )}
          </Card>
          <ul className="-mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted">
            {st.notes.map((n) => (
              <li key={n}>{sentence(n)}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** Chat card for retirement_status. */
export function RetirementCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Retirement>;
  const options = (ui.options ?? []) as Option[];
  if (!s.status || s.status === "not_set_up") {
    return (
      <Link href="/retirement" className="text-xs font-medium text-brand hover:underline">
        Set up your retirement plan →
      </Link>
    );
  }
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Corpus needed" value={big(s.corpus_needed)} icon={Target} secondary={{ "at age": String(s.retire_age ?? "") }} />
        <StatTile title="Projected" value={big(s.projected)} icon={Wallet} secondary={{ "of target": `${num(s.progress_pct)}%` }} tone={s.status === "behind" ? "critical" : "good"} />
      </div>
      <Progress value={Number(s.progress_pct ?? 0)} tone={tone(s.status)} />
      {options.length > 1 && (
        <div className="text-xs text-muted">
          {options.map((o) => `At ${o.retire_age}: ${inr(o.corpus_needed)}, SIP ${inr(o.required_sip)}/mo`).join(" · ")}
        </div>
      )}
      <Link href="/retirement" className="text-xs font-medium text-brand hover:underline">
        Open retirement planner →
      </Link>
    </div>
  );
}
