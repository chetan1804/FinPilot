"use client";

import { HeartPulse, Pencil, Plus, ReceiptIndianRupee, ShieldCheck, Trash2, Umbrella, Wallet } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { big } from "@/components/retirement";
import { Alert, Badge, Button, Card, CardHeader, PageHeader, Progress, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

/** Insurance check (ADR-0025): life and health cover against need. Facts, not products. */

type Kind = "term" | "health" | "life" | "accident";
type Frequency = "monthly" | "quarterly" | "half_yearly" | "yearly";
type Policy = { id: string; kind: Kind; name: string; cover: string; premium: string; frequency: Frequency; next_due: string | null; employer: boolean; yearly_premium: string };
type Profile = { annual_income: string | null; dependents: number; income_multiple: number; health_target: string };
type LifeStatus = "covered" | "close" | "short" | "none" | "not_needed" | "no_income";
type HealthStatus = "covered" | "employer_only" | "short" | "none";
type Life = { status: LifeStatus; need: string; income_part: string; loans: string; savings: string; have: string; gap: string; share_pct: string | null };
type Health = { status: HealthStatus; target: string; personal: string; employer: string; gap: string };
type Suggestion = { kind: Kind; name: string; premium: string; last_paid: string; times: number };
export type Insurance = {
  as_of: string;
  profile: Profile | null;
  income: string | null;
  income_source: "entered" | "tax_profile" | "estimated" | "none";
  policies: Policy[];
  life: Life;
  health: Health;
  yearly_premiums: string;
  premiums_pct_income: string | null;
  suggestions: Suggestion[];
  notes: string[];
};

const KINDS: Record<Kind, string> = { term: "Term life", health: "Health", life: "Other life (endowment, ULIP, money-back)", accident: "Personal accident" };
const FREQUENCIES: Record<Frequency, string> = { monthly: "a month", quarterly: "a quarter", half_yearly: "every 6 months", yearly: "a year" };
const LIFE: Record<LifeStatus, { label: string; tone: "good" | "warn" | "critical" | "neutral" }> = {
  covered: { label: "Enough", tone: "good" },
  close: { label: "Close", tone: "warn" },
  short: { label: "Short", tone: "critical" },
  none: { label: "No cover", tone: "critical" },
  not_needed: { label: "Not needed now", tone: "neutral" },
  no_income: { label: "Add your income", tone: "neutral" },
};
const HEALTH: Record<HealthStatus, { label: string; tone: "good" | "warn" | "critical" }> = {
  covered: { label: "Enough", tone: "good" },
  employer_only: { label: "Only through your job", tone: "warn" },
  short: { label: "Short", tone: "critical" },
  none: { label: "No cover", tone: "critical" },
};
const INCOME_SOURCE = { entered: "entered here", tax_profile: "from the Tax page", estimated: "estimated from salary credits", none: "unknown" };
const pct = (have: number, need: number) => (need > 0 ? (have / need) * 100 : 100);

type Draft = { kind: Kind; name: string; cover: string; premium: string; frequency: Frequency; next_due: string; employer: boolean };
const emptyDraft: Draft = { kind: "term", name: "", cover: "", premium: "", frequency: "yearly", next_due: "", employer: false };
const fromPolicy = (p: Policy): Draft => ({ kind: p.kind, name: p.name, cover: String(Number(p.cover)), premium: String(Number(p.premium)), frequency: p.frequency, next_due: p.next_due ?? "", employer: p.employer });

function PolicyForm({ initial, id, onDone, onCancel }: { initial: Draft; id: string | null; onDone: () => void; onCancel: () => void }) {
  const [d, setD] = useState<Draft>(initial);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setD({ ...d, [k]: e.target.value });
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = {
      kind: d.kind,
      name: d.name.trim(),
      cover: Number(d.cover),
      premium: Number(d.premium || 0),
      frequency: d.frequency,
      next_due: d.next_due || null,
      employer: d.kind === "health" && d.employer,
    };
    try {
      await postJson(id ? `/insurance/policies/${id}` : "/insurance/policies", body, id ? "PUT" : "POST");
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    }
  };
  return (
    <form onSubmit={save} aria-label={id ? "Edit policy" : "Add policy"} className="mt-3 grid gap-2 rounded-xl border border-border p-3 sm:grid-cols-2">
      <select aria-label="Type" className={inputClass} value={d.kind} onChange={set("kind")}>
        {Object.entries(KINDS).map(([k, label]) => (
          <option key={k} value={k}>
            {label}
          </option>
        ))}
      </select>
      <input aria-label="Name" className={inputClass} placeholder="Insurer or plan name" value={d.name} onChange={set("name")} required />
      <input aria-label="Cover" className={inputClass} inputMode="numeric" placeholder="₹ cover (sum assured)" value={d.cover} onChange={(e) => setD({ ...d, cover: e.target.value.replace(/[^\d.]/g, "") })} required />
      <div className="flex gap-2">
        <input aria-label="Premium" className={cx(inputClass, "min-w-0 flex-1")} inputMode="numeric" placeholder="₹ premium" value={d.premium} onChange={(e) => setD({ ...d, premium: e.target.value.replace(/[^\d.]/g, "") })} />
        <select aria-label="Paid" className={cx(inputClass, "shrink-0")} value={d.frequency} onChange={set("frequency")}>
          {Object.entries(FREQUENCIES).map(([k, label]) => (
            <option key={k} value={k}>
              {label}
            </option>
          ))}
        </select>
      </div>
      <label className="flex items-center gap-2 text-xs text-muted">
        next premium
        <input aria-label="Next premium" type="date" className={cx(inputClass, "flex-1")} value={d.next_due} onChange={set("next_due")} />
      </label>
      {d.kind === "health" && (
        <label className="flex items-center gap-2 text-sm">
          <input type="checkbox" checked={d.employer} onChange={(e) => setD({ ...d, employer: e.target.checked })} />
          Through my employer
        </label>
      )}
      {error && <p className="text-xs text-critical sm:col-span-2">{error}</p>}
      <div className="flex gap-2 sm:col-span-2">
        <Button type="submit" size="sm">
          {id ? "Save" : "Add"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
      </div>
    </form>
  );
}

function ProfileForm({ profile, income, onDone, onCancel }: { profile: Profile | null; income: string | null; onDone: () => void; onCancel?: () => void }) {
  const [d, setD] = useState({
    annual_income: profile?.annual_income ? String(Number(profile.annual_income)) : "",
    dependents: String(profile?.dependents ?? 0),
    income_multiple: String(profile?.income_multiple ?? 10),
    health_target: String(Number(profile?.health_target ?? 1_000_000)),
  });
  const [error, setError] = useState<string | null>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await postJson(
        "/insurance/profile",
        { annual_income: d.annual_income ? Number(d.annual_income) : null, dependents: Number(d.dependents), income_multiple: Number(d.income_multiple), health_target: Number(d.health_target) },
        "PUT",
      );
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    }
  };
  const field = (k: keyof typeof d) => (e: React.ChangeEvent<HTMLInputElement>) => setD({ ...d, [k]: e.target.value.replace(/[^\d]/g, "") });
  return (
    <form onSubmit={save} aria-label="Insurance details" className="grid gap-3 sm:grid-cols-2">
      <label className="flex flex-col gap-1 text-xs text-muted">
        Annual income
        <input aria-label="Annual income" className={inputClass} inputMode="numeric" placeholder={income ? `${inr(income)} (leave empty to use this)` : "₹ a year"} value={d.annual_income} onChange={field("annual_income")} />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted">
        People who rely on your income
        <input aria-label="Dependents" className={inputClass} type="number" min={0} max={20} value={d.dependents} onChange={field("dependents")} />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted">
        Years of income to replace
        <input aria-label="Years of income" className={inputClass} type="number" min={1} max={30} value={d.income_multiple} onChange={field("income_multiple")} />
      </label>
      <label className="flex flex-col gap-1 text-xs text-muted">
        Health cover target
        <input aria-label="Health cover target" className={inputClass} inputMode="numeric" value={d.health_target} onChange={field("health_target")} />
      </label>
      {error && <p className="text-xs text-critical sm:col-span-2">{error}</p>}
      <div className="flex gap-2 sm:col-span-2">
        <Button type="submit" size="sm">
          Save details
        </Button>
        {onCancel && (
          <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
            Cancel
          </Button>
        )}
      </div>
    </form>
  );
}

export function InsuranceView() {
  const [c, setC] = useState<Insurance | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [form, setForm] = useState<{ id: string | null; draft: Draft } | null>(null);
  const [editingProfile, setEditingProfile] = useState(false);
  const load = useCallback(async () => {
    try {
      setC(await api<Insurance>("/insurance"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the insurance check");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount
    void load();
  }, [load]);
  const done = () => {
    setForm(null);
    setEditingProfile(false);
    void load();
  };
  const remove = async (p: Policy) => {
    if (!window.confirm(`Remove ${p.name}?`)) return;
    await api(`/insurance/policies/${p.id}`, { method: "DELETE" });
    void load();
  };
  const life = c?.life;
  const health = c?.health;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Insurance check"
        subtitle="Whether your life and health cover is enough for the people who rely on you. Facts about cover, not products to buy. Ask in chat: “is my term cover enough?”"
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!c && !error && <Skeleton className="h-40" />}
      {c && life && health && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Life cover" value={big(life.have)} icon={Umbrella} secondary={life.need !== "0" ? { needed: big(life.need) } : undefined} tone={life.status === "short" || life.status === "none" ? "critical" : undefined} />
            <StatTile title="Health cover" value={big(Number(health.personal) + Number(health.employer))} icon={HeartPulse} secondary={{ target: big(health.target) }} tone={health.status === "short" || health.status === "none" ? "critical" : undefined} />
            <StatTile title="Premiums a year" value={inr(c.yearly_premiums)} icon={ReceiptIndianRupee} secondary={c.premiums_pct_income ? { "of income": `${c.premiums_pct_income}%` } : undefined} />
            <StatTile title="Annual income" value={c.income ? big(c.income) : "—"} icon={Wallet} secondary={{ source: INCOME_SOURCE[c.income_source] }} />
          </div>
          <div className="grid gap-4 lg:grid-cols-2">
            <Card>
              <CardHeader title="Life cover" subtitle="Term and other life policies, at their sum assured" icon={Umbrella} action={<Badge tone={LIFE[life.status].tone}>{LIFE[life.status].label}</Badge>} />
              {life.status === "not_needed" ? (
                <p className="text-sm text-muted">No one is recorded as relying on your income and you have no loans, so life cover isn&apos;t needed now. Update your details when that changes.</p>
              ) : life.status === "no_income" ? (
                <p className="text-sm text-muted">Add your annual income below to check your life cover.</p>
              ) : (
                <>
                  <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm" aria-label="How the need is worked out">
                    <dt className="text-muted">{c.profile?.income_multiple ?? 10} years of income</dt>
                    <dd className="text-right tabular-nums">{inr(life.income_part)}</dd>
                    <dt className="text-muted">plus loans</dt>
                    <dd className="text-right tabular-nums">{inr(life.loans)}</dd>
                    <dt className="text-muted">less savings</dt>
                    <dd className="text-right tabular-nums">−{inr(life.savings)}</dd>
                    <dt className="font-medium">Cover needed</dt>
                    <dd className="text-right font-medium tabular-nums">{inr(life.need)}</dd>
                    <dt className="font-medium">You have</dt>
                    <dd className="text-right font-medium tabular-nums">{inr(life.have)}</dd>
                  </dl>
                  <div className="mt-3">
                    <Progress value={pct(Number(life.have), Number(life.need))} tone={LIFE[life.status].tone === "neutral" ? "good" : (LIFE[life.status].tone as "good" | "warn" | "critical")} />
                  </div>
                  {Number(life.gap) > 0 && <p className="mt-2 text-sm">{inr(life.gap)} more cover would close the gap.</p>}
                </>
              )}
            </Card>
            <Card>
              <CardHeader title="Health cover" subtitle="Personal and employer policies" icon={HeartPulse} action={<Badge tone={HEALTH[health.status].tone}>{HEALTH[health.status].label}</Badge>} />
              <dl className="grid grid-cols-[1fr_auto] gap-x-4 gap-y-1 text-sm">
                <dt className="text-muted">Your own policies</dt>
                <dd className="text-right tabular-nums">{inr(health.personal)}</dd>
                <dt className="text-muted">Through your employer</dt>
                <dd className="text-right tabular-nums">{inr(health.employer)}</dd>
                <dt className="font-medium">Target</dt>
                <dd className="text-right font-medium tabular-nums">{inr(health.target)}</dd>
              </dl>
              <div className="mt-3">
                <Progress value={pct(Number(health.personal) + Number(health.employer), Number(health.target))} tone={HEALTH[health.status].tone} />
              </div>
              {Number(health.employer) > 0 && <p className="mt-2 text-xs text-muted">Employer cover ends when you leave the job, often when new cover is hardest to buy.</p>}
            </Card>
          </div>
          <Card>
            <CardHeader
              title="Your policies"
              icon={ShieldCheck}
              action={
                !form && (
                  <Button size="sm" variant="secondary" onClick={() => setForm({ id: null, draft: emptyDraft })}>
                    <Plus className="h-3.5 w-3.5" aria-hidden /> Add policy
                  </Button>
                )
              }
            />
            {c.policies.length === 0 && !form && <p className="text-sm text-muted">No policies added yet.</p>}
            <ul className="flex flex-col divide-y divide-border" aria-label="Policies">
              {c.policies.map((p) => (
                <li key={p.id} className="flex items-center justify-between gap-3 py-2 text-sm">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <Badge tone="brand">{KINDS[p.kind].split(" (")[0]}</Badge>
                      <span className="truncate">{p.name}</span>
                      {p.employer && <Badge>employer</Badge>}
                    </div>
                    <p className="mt-0.5 text-xs text-muted">
                      Cover {inr(p.cover)}
                      {Number(p.premium) > 0 && ` · ${inr(p.premium)} ${FREQUENCIES[p.frequency]}`}
                      {p.next_due && ` · next ${new Date(`${p.next_due}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}`}
                    </p>
                  </div>
                  <div className="flex gap-1">
                    <Button size="sm" variant="ghost" aria-label={`Edit ${p.name}`} onClick={() => setForm({ id: p.id, draft: fromPolicy(p) })}>
                      <Pencil className="h-3.5 w-3.5" aria-hidden />
                    </Button>
                    <Button size="sm" variant="ghost" aria-label={`Remove ${p.name}`} onClick={() => void remove(p)}>
                      <Trash2 className="h-3.5 w-3.5" aria-hidden />
                    </Button>
                  </div>
                </li>
              ))}
            </ul>
            {form && <PolicyForm key={form.id ?? form.draft.name} initial={form.draft} id={form.id} onDone={done} onCancel={() => setForm(null)} />}
          </Card>
          {c.suggestions.length > 0 && (
            <Card>
              <CardHeader title="Found in your bank" subtitle="Premiums that match no policy yet. Add them so the check counts their cover." icon={ReceiptIndianRupee} />
              <ul className="flex flex-col gap-2 text-sm" aria-label="Found in your bank">
                {c.suggestions.map((s) => (
                  <li key={s.name} className="flex items-center justify-between gap-3">
                    <span>
                      {s.name} · {inr(s.premium)} on {new Date(`${s.last_paid}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" })}
                      {s.times > 1 && <span className="text-xs text-muted"> ({s.times} payments)</span>}
                    </span>
                    <Button size="sm" variant="secondary" onClick={() => setForm({ id: null, draft: { ...emptyDraft, kind: s.kind, name: s.name, premium: String(Number(s.premium)) } })}>
                      Add {s.name}
                    </Button>
                  </li>
                ))}
              </ul>
            </Card>
          )}
          <Card>
            <CardHeader
              title="Your details"
              subtitle={c.profile ? `${c.profile.dependents} dependent(s) · ${c.profile.income_multiple} years of income · health target ${big(c.profile.health_target)}` : "Using defaults until you save your own."}
              icon={Wallet}
              action={
                c.profile &&
                !editingProfile && (
                  <Button size="sm" variant="ghost" onClick={() => setEditingProfile(true)}>
                    <Pencil className="h-3.5 w-3.5" aria-hidden /> Edit details
                  </Button>
                )
              }
            />
            {(!c.profile || editingProfile) && <ProfileForm profile={c.profile} income={c.income} onDone={done} onCancel={c.profile ? () => setEditingProfile(false) : undefined} />}
          </Card>
          {c.notes.length > 0 && (
            <ul className="flex flex-col gap-1 text-xs text-muted">
              {c.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export function InsuranceCard({ ui }: { ui: Record<string, unknown> }) {
  const life = (ui.life ?? {}) as Partial<Life>;
  const health = (ui.health ?? {}) as Partial<Health>;
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Life cover" value={big(life.have)} icon={Umbrella} secondary={life.need && life.need !== "0" ? { needed: big(life.need) } : undefined} tone={life.status === "short" || life.status === "none" ? "critical" : undefined} />
        <StatTile title="Health cover" value={big(Number(health.personal ?? 0) + Number(health.employer ?? 0))} icon={HeartPulse} secondary={health.target ? { target: big(health.target) } : undefined} tone={health.status === "short" || health.status === "none" ? "critical" : undefined} />
      </div>
      <Link href="/insurance" className="text-xs font-medium text-brand hover:underline">
        Open insurance check →
      </Link>
    </div>
  );
}
