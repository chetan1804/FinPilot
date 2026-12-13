"use client";

import { CalendarClock, PiggyBank, Plus, Target, Trash2 } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { Alert, Button, Card, CardHeader, EmptyState, PageHeader, Progress, Skeleton, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

type BudgetStatus = {
  budget_id: string;
  category: string;
  period: string;
  limit: string;
  spent: string;
  remaining: string;
  used_pct: string;
  projected: string | null;
  projected_over: string | null;
  period_start: string;
  period_end: string;
};
type Goal = { id: string; name: string; target_amount: string; saved_amount: string; target_date: string | null };
type Category = { id: string; name: string; kind: string };

const firstOfMonth = () => {
  const d = new Date();
  return `${d.getFullYear()}-${String(d.getMonth() + 1).padStart(2, "0")}-01`;
};

function monthsUntil(date: string) {
  const d = new Date(date);
  const now = new Date();
  return (d.getFullYear() - now.getFullYear()) * 12 + d.getMonth() - now.getMonth();
}

export function Budgets() {
  const [budgets, setBudgets] = useState<BudgetStatus[] | null>(null);
  const [goals, setGoals] = useState<Goal[] | null>(null);
  const [categories, setCategories] = useState<Category[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showBudgetForm, setShowBudgetForm] = useState(false);
  const [showGoalForm, setShowGoalForm] = useState(false);

  const load = useCallback(async () => {
    const [b, g] = await Promise.all([api<BudgetStatus[]>("/insights/budgets"), api<Goal[]>("/goals")]);
    setBudgets(b);
    setGoals(g);
  }, []);

  useEffect(() => {
    Promise.all([api<BudgetStatus[]>("/insights/budgets"), api<Goal[]>("/goals")])
      .then(([b, g]) => {
        setBudgets(b);
        setGoals(g);
      })
      .catch((e) => setError(String(e.message ?? e)));
    api<Category[]>("/categories")
      .then((c) => setCategories(c.filter((x) => x.kind === "expense")))
      .catch(() => undefined);
  }, [load]);

  async function run(fn: () => Promise<unknown>) {
    setError(null);
    try {
      await fn();
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Something went wrong");
    }
  }

  const totalLimit = budgets?.reduce((s, b) => s + Number(b.limit), 0) ?? 0;
  const totalSpent = budgets?.reduce((s, b) => s + Number(b.spent), 0) ?? 0;

  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="Budgets & goals"
        subtitle="Set limits per category and track savings goals. You can also ask in chat; the assistant proposes the change and waits for your approval."
      />
      {error && <Alert tone="critical">{error}</Alert>}

      <Card>
        <CardHeader
          title="Monthly budgets"
          subtitle={budgets?.length ? `${inr(totalSpent)} spent of ${inr(totalLimit)} budgeted` : undefined}
          icon={Target}
          action={
            <Button size="sm" variant="secondary" onClick={() => setShowBudgetForm((v) => !v)}>
              <Plus className="h-3.5 w-3.5" aria-hidden /> New budget
            </Button>
          }
        />
        {showBudgetForm && (
          <form
            className="mb-5 flex flex-col gap-2 rounded-xl bg-panel p-3 sm:flex-row"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              run(() =>
                postJson("/budgets", {
                  category_id: f.get("category_id") || null,
                  amount: String(f.get("amount")),
                  period: "monthly",
                  starts_on: firstOfMonth(),
                }),
              ).then(() => setShowBudgetForm(false));
            }}
          >
            <select name="category_id" aria-label="Budget category" className={`${inputClass} flex-1`}>
              <option value="">Overall (all spending)</option>
              {categories.map((c) => (
                <option key={c.id} value={c.id}>
                  {c.name}
                </option>
              ))}
            </select>
            <input name="amount" aria-label="Monthly limit" type="number" min={1} step="1" required placeholder="Monthly limit (₹)" className={inputClass} />
            <Button type="submit">Save budget</Button>
          </form>
        )}
        {budgets === null ? (
          <div className="grid gap-3 sm:grid-cols-2">
            {[0, 1, 2, 3].map((i) => (
              <Skeleton key={i} className="h-24 rounded-xl" />
            ))}
          </div>
        ) : budgets.length ? (
          <ul className="grid gap-3 sm:grid-cols-2">
            {budgets.map((b) => {
              const used = Number(b.used_pct);
              const over = b.projected_over && Number(b.projected_over) > 0;
              return (
                <li key={b.budget_id} className="group rounded-xl border border-border p-4">
                  <div className="flex items-start justify-between gap-2">
                    <div>
                      <p className="font-medium">{b.category}</p>
                      <p className="text-xs text-muted">
                        {b.period} · {b.period_start} → {b.period_end}
                      </p>
                    </div>
                    <button
                      aria-label={`Delete ${b.category} budget`}
                      className="rounded-md p-1 text-muted opacity-0 hover:text-critical focus:opacity-100 group-hover:opacity-100"
                      onClick={() => run(() => api(`/budgets/${b.budget_id}`, { method: "DELETE" }))}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </button>
                  </div>
                  <div className="mt-3 flex items-baseline justify-between text-sm tabular">
                    <span className="text-lg font-semibold">{inr(b.spent)}</span>
                    <span className="text-muted">of {inr(b.limit)}</span>
                  </div>
                  <div className="mt-2">
                    <Progress value={used} />
                  </div>
                  <p className={`mt-2 text-xs ${used >= 100 || over ? "text-critical" : "text-muted"}`}>
                    {used >= 100
                      ? `Over by ${inr(Number(b.spent) - Number(b.limit))}`
                      : over
                        ? `On track to go over by ${inr(b.projected_over)}`
                        : `${inr(b.remaining)} left · ${Math.round(used)}% used`}
                  </p>
                </li>
              );
            })}
          </ul>
        ) : (
          <EmptyState icon={Target} title="No budgets yet">
            Create one above, or ask in chat: “Set a dining budget of 6000”.
          </EmptyState>
        )}
      </Card>

      <Card>
        <CardHeader
          title="Savings goals"
          subtitle="Plan what each goal needs every month in the goal planner"
          icon={PiggyBank}
          action={
            <div className="flex items-center gap-2">
              <Link href="/goals" className="text-xs font-medium text-brand hover:underline">
                Goal planner →
              </Link>
              <Button size="sm" variant="secondary" onClick={() => setShowGoalForm((v) => !v)}>
                <Plus className="h-3.5 w-3.5" aria-hidden /> New goal
              </Button>
            </div>
          }
        />
        {showGoalForm && (
          <form
            className="mb-5 grid gap-2 rounded-xl bg-panel p-3 sm:grid-cols-[1fr_160px_160px_160px_auto]"
            onSubmit={(e) => {
              e.preventDefault();
              const f = new FormData(e.currentTarget);
              run(() =>
                postJson("/goals", {
                  name: f.get("name"),
                  target_amount: String(f.get("target_amount")),
                  saved_amount: String(f.get("saved_amount") || "0"),
                  target_date: f.get("target_date") || null,
                }),
              ).then(() => setShowGoalForm(false));
            }}
          >
            <input name="name" aria-label="Goal name" required maxLength={120} placeholder="e.g. Emergency fund" className={inputClass} />
            <input name="target_amount" aria-label="Target amount" type="number" min={1} required placeholder="Target (₹)" className={inputClass} />
            <input name="saved_amount" aria-label="Saved so far" type="number" min={0} placeholder="Saved (₹)" className={inputClass} />
            <input name="target_date" aria-label="Target date" type="date" className={inputClass} />
            <Button type="submit">Save goal</Button>
          </form>
        )}
        {goals === null ? (
          <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2].map((i) => (
              <Skeleton key={i} className="h-32 rounded-xl" />
            ))}
          </div>
        ) : goals.length ? (
          <ul className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {goals.map((g) => {
              const target = Number(g.target_amount);
              const saved = Number(g.saved_amount);
              const pct = target ? (saved / target) * 100 : 0;
              const months = g.target_date ? monthsUntil(g.target_date) : null;
              const perMonth = months && months > 0 ? (target - saved) / months : null;
              return (
                <li key={g.id} className="group rounded-xl border border-border p-4">
                  <div className="flex items-start justify-between gap-2">
                    <p className="font-medium">{g.name}</p>
                    <button
                      aria-label={`Delete goal ${g.name}`}
                      className="rounded-md p-1 text-muted opacity-0 hover:text-critical focus:opacity-100 group-hover:opacity-100"
                      onClick={() => run(() => api(`/goals/${g.id}`, { method: "DELETE" }))}
                    >
                      <Trash2 className="h-4 w-4" aria-hidden />
                    </button>
                  </div>
                  <div className="mt-2 flex items-baseline justify-between text-sm tabular">
                    <span className="text-lg font-semibold">{inr(saved)}</span>
                    <span className="text-muted">of {inr(target)}</span>
                  </div>
                  <div className="mt-2">
                    <Progress value={pct} tone="good" />
                  </div>
                  <p className="mt-2 flex items-center gap-1 text-xs text-muted">
                    {g.target_date && <CalendarClock className="h-3 w-3" aria-hidden />}
                    {pct >= 100
                      ? "Goal reached"
                      : g.target_date
                        ? `${g.target_date}${perMonth ? ` · save ${inr(perMonth)}/month` : ""}`
                        : `${Math.round(pct)}% saved`}
                  </p>
                </li>
              );
            })}
          </ul>
        ) : (
          <EmptyState icon={PiggyBank} title="No goals yet">
            Add a goal, for example a ₹1.5L emergency fund by next December.
          </EmptyState>
        )}
      </Card>
    </div>
  );
}
