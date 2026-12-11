"use client";

import { CalendarCheck, Info, Landmark, PiggyBank, Scale, TrendingUp } from "lucide-react";
import { useEffect, useRef, useState } from "react";
import { LineChart, StatTile } from "@/components/charts";
import { Alert, Badge, Card, CardHeader, cx, inputClass } from "@/components/ui";
import { ApiError, inr, postJson } from "@/lib/api";

/** Response of POST /simulate/prepay-vs-invest and of the simulate_prepay_vs_invest tool. Money
 * fields are Decimal strings. */
export type PrepayResult = {
  kind: "prepay_vs_invest";
  assumptions: {
    loan_outstanding: string;
    loan_rate_pct: string;
    remaining_months: number;
    current_emi: string;
    lump_sum: string;
    expected_return_pct: string;
    inflation_pct: string;
    years: number;
    mode: "reduce_tenure" | "reduce_emi";
    notes: string[];
  };
  new_emi: string;
  remaining_months_after_prepay: number;
  months_saved: number;
  interest_saved: string;
  net_worth_prepay: string;
  net_worth_invest: string;
  difference: string;
  ahead_at_assumed_return: "prepay" | "invest" | "equal";
  breakeven_return_pct: string | null;
  net_worth_prepay_today_money: string;
  net_worth_invest_today_money: string;
  yearly: { year: number; prepay: string; invest: string }[];
  disclaimer: string;
};

type Scenario = {
  loan_outstanding: number;
  loan_rate_pct: number;
  remaining_years: number;
  lump_sum: number;
  expected_return_pct: number;
  years: number;
  mode: "reduce_tenure" | "reduce_emi";
  inflation_pct: number;
};

export const DEFAULT_SCENARIO: Scenario = {
  loan_outstanding: 3_000_000,
  loan_rate_pct: 8.5,
  remaining_years: 15,
  lump_sum: 200_000,
  expected_return_pct: 12,
  years: 10,
  mode: "reduce_tenure",
  inflation_pct: 6,
};

function fromResult(r: PrepayResult): Scenario {
  const a = r.assumptions;
  return {
    loan_outstanding: Number(a.loan_outstanding),
    loan_rate_pct: Number(a.loan_rate_pct),
    remaining_years: Math.round((a.remaining_months / 12) * 10) / 10,
    lump_sum: Number(a.lump_sum),
    expected_return_pct: Number(a.expected_return_pct),
    years: a.years,
    mode: a.mode,
    inflation_pct: Number(a.inflation_pct),
  };
}

const months = (m: number) => (m >= 12 ? `${Math.floor(m / 12)}y ${m % 12}m` : `${m}m`);

/** Prepay-vs-invest scenario: chart, key numbers and assumption controls. Moving a control re-runs
 * the same deterministic maths on the server (no LLM), debounced. */
export function WhatIfCard({ initial, editableLoan = false }: { initial?: PrepayResult; editableLoan?: boolean }) {
  const [scenario, setScenario] = useState<Scenario>(initial ? fromResult(initial) : DEFAULT_SCENARIO);
  const [result, setResult] = useState<PrepayResult | null>(initial ?? null);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const skipFirst = useRef(Boolean(initial));

  useEffect(() => {
    if (skipFirst.current) {
      skipFirst.current = false;
      return;
    }
    let live = true;
    const timer = setTimeout(() => {
      setBusy(true);
      postJson<PrepayResult>("/simulate/prepay-vs-invest", scenario)
        .then((r) => {
          if (!live) return;
          setResult(r);
          setError(null);
        })
        .catch((e: unknown) => live && setError(e instanceof ApiError ? e.message : "Could not run the scenario"))
        .finally(() => live && setBusy(false));
    }, 250);
    return () => {
      live = false;
      clearTimeout(timer);
    };
  }, [scenario]);

  const set = <K extends keyof Scenario>(k: K, v: Scenario[K]) => setScenario((s) => ({ ...s, [k]: v }));
  const r = result;
  const breakeven = r?.breakeven_return_pct != null ? Number(r.breakeven_return_pct) : null;

  return (
    <Card data-testid="what-if" className="not-prose w-full">
      <CardHeader
        title="Prepay the loan or invest?"
        subtitle={`${inr(scenario.lump_sum)} lump sum · net worth = investments minus loan still owed`}
        icon={Scale}
        action={busy ? <Badge tone="brand">Updating…</Badge> : undefined}
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {r && (
        <>
          <div className="grid grid-cols-2 gap-3 xl:grid-cols-4">
            <StatTile
              title={`Net worth if prepaid (yr ${scenario.years})`}
              value={inr(r.net_worth_prepay)}
              icon={Landmark}
              tone={r.ahead_at_assumed_return === "prepay" ? "good" : undefined}
            />
            <StatTile
              title={`Net worth if invested (yr ${scenario.years})`}
              value={inr(r.net_worth_invest)}
              icon={TrendingUp}
              tone={r.ahead_at_assumed_return === "invest" ? "good" : undefined}
            />
            <StatTile title="Interest saved by prepaying" value={inr(r.interest_saved)} icon={PiggyBank} />
            <StatTile
              title={scenario.mode === "reduce_emi" ? "New EMI after prepaying" : "Loan ends sooner by"}
              value={scenario.mode === "reduce_emi" ? inr(r.new_emi) : months(r.months_saved)}
              icon={CalendarCheck}
            />
          </div>
          <div className="mt-4">
            <LineChart
              title="Net worth: prepay vs invest"
              hideTitle
              zeroLine
              series={[
                { name: "prepay", points: r.yearly.map((p) => [`Yr ${p.year}`, Number(p.prepay)]) },
                { name: "invest", points: r.yearly.map((p) => [`Yr ${p.year}`, Number(p.invest)]) },
              ]}
            />
          </div>
          {breakeven !== null && (
            <p className="mt-3 flex gap-2 rounded-lg bg-brand-soft px-3 py-2 text-sm" data-testid="breakeven">
              <Info className="mt-0.5 h-4 w-4 shrink-0 text-brand" aria-hidden />
              <span>
                Investing finishes ahead only if returns beat <strong>{breakeven.toFixed(2)}% a year</strong>.
                Prepaying earns the loan&apos;s rate with certainty; market returns are not guaranteed.
              </span>
            </p>
          )}
        </>
      )}

      <fieldset className="mt-5 grid gap-4 sm:grid-cols-2">
        <legend className="mb-2 text-xs font-semibold uppercase tracking-wide text-muted">Assumptions</legend>
        <Slider label="Expected return" unit="% a year" min={0} max={20} step={0.5} value={scenario.expected_return_pct} onChange={(v) => set("expected_return_pct", v)} />
        <Slider label="Compare over" unit="years" min={1} max={30} step={1} value={scenario.years} onChange={(v) => set("years", v)} />
        <NumberField label="Lump sum (₹)" value={scenario.lump_sum} onChange={(v) => set("lump_sum", v)} />
        <div>
          <span className="mb-1 block text-xs font-medium">After prepaying</span>
          <div className="inline-flex rounded-lg border border-border p-0.5" role="radiogroup" aria-label="After prepaying">
            {(
              [
                ["reduce_tenure", "Finish sooner"],
                ["reduce_emi", "Lower EMI"],
              ] as const
            ).map(([mode, label]) => (
              <button
                key={mode}
                type="button"
                role="radio"
                aria-checked={scenario.mode === mode}
                onClick={() => set("mode", mode)}
                className={cx(
                  "rounded-md px-3 py-1 text-xs font-medium",
                  scenario.mode === mode ? "bg-brand text-brand-fg" : "text-muted hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        {editableLoan && (
          <>
            <NumberField label="Loan outstanding (₹)" value={scenario.loan_outstanding} onChange={(v) => set("loan_outstanding", v)} />
            <NumberField label="Loan interest rate (%)" value={scenario.loan_rate_pct} step={0.05} onChange={(v) => set("loan_rate_pct", v)} />
            <NumberField label="Years left on the loan" value={scenario.remaining_years} step={0.5} onChange={(v) => set("remaining_years", v)} />
            <NumberField label="Inflation (%)" value={scenario.inflation_pct} step={0.5} onChange={(v) => set("inflation_pct", v)} />
          </>
        )}
      </fieldset>
      {r && (
        <details className="mt-4 text-xs text-muted">
          <summary className="cursor-pointer">How this is calculated</summary>
          <ul className="mt-2 list-disc space-y-1 pl-5">
            <li>
              Loan {inr(r.assumptions.loan_outstanding)} at {Number(r.assumptions.loan_rate_pct)}%, EMI{" "}
              {inr(r.assumptions.current_emi)}, {months(r.assumptions.remaining_months)} left.
            </li>
            {r.assumptions.notes.map((n) => (
              <li key={n}>{n.charAt(0).toUpperCase() + n.slice(1)}.</li>
            ))}
            <li>
              In today&apos;s money ({Number(r.assumptions.inflation_pct)}% inflation): prepay{" "}
              {inr(r.net_worth_prepay_today_money)}, invest {inr(r.net_worth_invest_today_money)}.
            </li>
          </ul>
          <p className="mt-2">{r.disclaimer}</p>
        </details>
      )}
    </Card>
  );
}

function Slider({
  label,
  unit,
  value,
  onChange,
  ...range
}: {
  label: string;
  unit: string;
  value: number;
  min: number;
  max: number;
  step: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1 flex justify-between text-xs font-medium">
        {label}
        <span className="tabular-nums text-muted">
          {value} {unit}
        </span>
      </span>
      <input type="range" {...range} value={value} onChange={(e) => onChange(Number(e.target.value))} className="w-full accent-[var(--brand)]" />
    </label>
  );
}

function NumberField({
  label,
  value,
  step = 1000,
  onChange,
}: {
  label: string;
  value: number;
  step?: number;
  onChange: (v: number) => void;
}) {
  return (
    <label className="block">
      <span className="mb-1 block text-xs font-medium">{label}</span>
      <input
        type="number"
        min={0}
        step={step}
        value={value}
        onChange={(e) => e.target.value !== "" && onChange(Number(e.target.value))}
        className={inputClass}
      />
    </label>
  );
}
