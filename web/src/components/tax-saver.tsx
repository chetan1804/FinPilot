"use client";

import { Landmark, Plus, Scale, ShieldCheck, Undo2, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { date } from "@/components/portfolio";
import { Alert, Badge, Button, Card, CardHeader, Progress, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

/** Tax saver (ADR-0019): deductions found and entered, 80C progress, old vs new regime. */

type Section = "80C" | "80CCD1B" | "80D_self" | "80D_parents" | "80TTA" | "24B";
type Item = {
  id: string | null;
  key: string | null;
  section: Section;
  label: string;
  amount: string;
  on: string | null;
  source: "bank" | "portfolio" | "manual";
  evidence?: string | null;
};
type SectionStatus = { section: Section; label: string; claimed: string; limit: string; allowed: string; left: string };
type Regime = { regime: "old" | "new"; gross_income: string; standard_deduction: string; deductions: string; taxable: string; rebate: string; cess: string; tax: string; marginal_rate_pct: string };
type Comparison = { old: Regime; new: Regime; better: "old" | "new" | "same"; saving: string; breakeven_deductions: string | null };
export type TaxStatus = {
  fy: string;
  as_of: string;
  days_left: number;
  salary: string | null;
  salary_source: "entered" | "estimated" | "none";
  salary_monthly_credit: string | null;
  other_income: string;
  parents_senior: boolean;
  items: Item[];
  excluded: Item[];
  sections: SectionStatus[];
  used_80c: string;
  left_80c: string;
  comparison: Comparison | null;
  notes: string[];
};

const SECTION_NAMES: Record<Section, string> = {
  "80C": "80C",
  "80CCD1B": "80CCD(1B) · NPS",
  "80D_self": "80D · self & family",
  "80D_parents": "80D · parents",
  "80TTA": "80TTA · savings interest",
  "24B": "24(b) · home-loan interest",
};
const SOURCE_LABEL: Record<Item["source"], string> = { bank: "found in bank", portfolio: "found in funds", manual: "added by you" };
const sentence = (n: string) => `${n.charAt(0).toUpperCase()}${n.slice(1)}.`;

function RegimeColumn({ r, best }: { r: Regime; best: boolean }) {
  const rows: [string, string][] = [
    ["Gross income", inr(r.gross_income)],
    ["Standard deduction", `−${inr(r.standard_deduction)}`],
    ["Deductions", `−${inr(r.deductions)}`],
    ["Taxable income", inr(r.taxable)],
    ["Rebate (87A)", `−${inr(r.rebate)}`],
    ["Cess (4%)", inr(r.cess)],
  ];
  return (
    <div className={cx("rounded-2xl border p-4", best ? "border-good bg-good-soft/40" : "border-border")}>
      <div className="flex flex-wrap items-center justify-between gap-1">
        <h3 className="whitespace-nowrap text-sm font-semibold">{r.regime === "old" ? "Old regime" : "New regime"}</h3>
        {best && <Badge tone="good">costs less</Badge>}
      </div>
      <div className="mt-2 text-2xl font-semibold tabular">{inr(r.tax)}</div>
      <dl className="mt-3 space-y-1 text-xs">
        {rows.map(([k, v]) => (
          <div key={k} className="flex justify-between gap-2">
            <dt className="text-muted">{k}</dt>
            <dd className="tabular">{v}</dd>
          </div>
        ))}
      </dl>
    </div>
  );
}

export function RegimeCompare({ c }: { c: Comparison }) {
  return (
    <div>
      <div className="grid gap-4 sm:grid-cols-2">
        <RegimeColumn r={c.old} best={c.better === "old"} />
        <RegimeColumn r={c.new} best={c.better === "new"} />
      </div>
      <p className="mt-3 text-sm">
        {c.better === "same" ? (
          "Both regimes cost the same."
        ) : (
          <>
            The <span className="font-semibold">{c.better} regime</span> costs <span className="font-semibold tabular text-good">{inr(c.saving)}</span> less a year.
          </>
        )}{" "}
        {c.better === "new" &&
          (c.breakeven_deductions ? (
            <span className="text-muted">The old regime would need {inr(c.breakeven_deductions)} of deductions to match.</span>
          ) : (
            <span className="text-muted">Even the maximum old-regime deductions wouldn&apos;t match it.</span>
          ))}
      </p>
    </div>
  );
}

function SalaryForm({ st, onSaved }: { st: TaxStatus; onSaved: (s: TaxStatus) => void }) {
  const [salary, setSalary] = useState(st.salary_source === "entered" ? String(Number(st.salary)) : "");
  const [parents, setParents] = useState(st.parents_senior);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true);
    try {
      const body = { fy: st.fy, annual_salary: salary === "" ? null : Number(salary), parents_senior: parents };
      onSaved(await postJson<TaxStatus>("/tax-saver/profile", body, "PUT"));
      setError(null);
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    } finally {
      setBusy(false);
    }
  };
  return (
    <form onSubmit={save} className="flex flex-wrap items-end gap-3">
      <label className="flex flex-col gap-1 text-xs text-muted">
        Gross salary for FY {st.fy} (₹ a year)
        <input
          className={cx(inputClass, "w-48 text-foreground")}
          inputMode="numeric"
          placeholder={st.salary_source === "estimated" ? `about ${Number(st.salary).toLocaleString("en-IN")}` : "e.g. 1800000"}
          value={salary}
          onChange={(e) => setSalary(e.target.value.replace(/[^\d]/g, ""))}
          aria-label="Gross salary"
        />
      </label>
      <label className="flex h-9 items-center gap-2 text-sm">
        <input type="checkbox" checked={parents} onChange={(e) => setParents(e.target.checked)} /> Parents are 60 or older
      </label>
      <Button type="submit" variant="secondary" disabled={busy}>
        Save
      </Button>
      {error && <span className="text-xs text-critical">{error}</span>}
    </form>
  );
}

function AddDeduction({ fy, onAdded }: { fy: string; onAdded: () => void }) {
  const [section, setSection] = useState<Section>("80C");
  const [label, setLabel] = useState("");
  const [amount, setAmount] = useState("");
  const [error, setError] = useState<string | null>(null);
  const add = async (e: React.FormEvent) => {
    e.preventDefault();
    try {
      await postJson("/tax-saver/entries", { fy, section, label: label.trim(), amount: Number(amount) });
      setLabel("");
      setAmount("");
      setError(null);
      onAdded();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not add");
    }
  };
  return (
    <form onSubmit={add} className="mt-4 flex flex-wrap items-end gap-2 border-t border-border pt-4">
      <select aria-label="Section" className={cx(inputClass, "w-auto")} value={section} onChange={(e) => setSection(e.target.value as Section)}>
        {(Object.keys(SECTION_NAMES) as Section[]).filter((s) => s !== "80TTA").map((s) => (
          <option key={s} value={s}>
            {SECTION_NAMES[s]}
          </option>
        ))}
      </select>
      <input aria-label="What it is" className={cx(inputClass, "w-44")} placeholder="e.g. EPF" value={label} onChange={(e) => setLabel(e.target.value)} required />
      <input
        aria-label="Amount"
        className={cx(inputClass, "w-32")}
        inputMode="numeric"
        placeholder="₹ this year"
        value={amount}
        onChange={(e) => setAmount(e.target.value.replace(/[^\d]/g, ""))}
        required
      />
      <Button type="submit" variant="secondary" disabled={!label.trim() || !amount}>
        <Plus className="h-4 w-4" aria-hidden /> Add
      </Button>
      {error && <span className="text-xs text-critical">{error}</span>}
    </form>
  );
}

function ItemRow({ item, onRemove }: { item: Item; onRemove: () => void }) {
  return (
    <li className="flex items-center justify-between gap-3 py-2">
      <div className="min-w-0">
        <div className="text-sm font-medium">
          {item.label} <span className="ml-1 text-xs font-normal text-muted">{SECTION_NAMES[item.section]}</span>
        </div>
        <div className="truncate text-xs text-muted">
          {SOURCE_LABEL[item.source]}
          {item.on ? ` · ${date(item.on)}` : ""}
          {item.evidence ? ` · ${item.evidence}` : ""}
        </div>
      </div>
      <div className="flex items-center gap-2">
        <span className="tabular text-sm">{inr(item.amount)}</span>
        <button
          type="button"
          onClick={onRemove}
          className="rounded p-1 text-muted hover:bg-panel hover:text-foreground"
          aria-label={item.source === "manual" ? `Remove ${item.label}` : `Not a deduction: ${item.label}`}
          title={item.source === "manual" ? "Remove" : "Not a deduction"}
        >
          <X className="h-3.5 w-3.5" aria-hidden />
        </button>
      </div>
    </li>
  );
}

const previousFy = (fy: string) => {
  const start = Number(fy.slice(0, 4)) - 1;
  return `${start}-${String(start + 1).slice(2)}`;
};

export function TaxSaverSection() {
  const [fy, setFy] = useState<string | null>(null);
  const [current, setCurrent] = useState<string | null>(null);
  const [st, setSt] = useState<TaxStatus | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const next = await api<TaxStatus>(`/tax-saver${fy ? `?fy=${fy}` : ""}`);
      setSt(next);
      setCurrent((c) => c ?? next.fy);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load your deductions");
    }
  }, [fy]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- data load
    void load();
  }, [load]);

  if (error) return <Alert tone="critical">{error}</Alert>;
  if (!st) return null;

  const remove = async (item: Item) => {
    try {
      if (item.source === "manual" && item.id) await api(`/tax-saver/entries/${item.id}`, { method: "DELETE" });
      else if (item.key) await postJson("/tax-saver/exclusions", { fy: st.fy, key: item.key, label: item.label });
      await load();
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not update");
    }
  };
  const restore = async (item: Item) => {
    if (!item.key) return;
    setSt(await api<TaxStatus>(`/tax-saver/exclusions?fy=${st.fy}&key=${encodeURIComponent(item.key)}`, { method: "DELETE" }));
  };
  const s80c = st.sections.find((s) => s.section === "80C");
  const others = st.sections.filter((s) => s.section !== "80C" && Number(s.claimed) > 0);

  return (
    <>
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile title="80C used" value={inr(st.used_80c)} icon={ShieldCheck} secondary={{ left: inr(st.left_80c) }} />
        <StatTile
          title={st.days_left > 0 ? "Days left" : "Year closed"}
          value={st.days_left > 0 ? String(st.days_left) : "0"}
          icon={Landmark}
          secondary={{ "FY ends": `31 Mar ${Number(st.fy.slice(0, 4)) + 1}` }}
        />
        <StatTile title="Old regime" value={st.comparison ? inr(st.comparison.old.tax) : "—"} icon={Scale} />
        <StatTile title="New regime" value={st.comparison ? inr(st.comparison.new.tax) : "—"} tone={st.comparison?.better === "new" ? "good" : undefined} icon={Scale} />
      </div>
      <div className="grid gap-6 lg:grid-cols-5">
        <Card className="lg:col-span-3">
          <CardHeader
            title="Old vs new regime"
            subtitle="Tax for the year, including 4% cess"
            icon={Scale}
            action={
              current && (
                <>
                  <label className="sr-only" htmlFor="tax-fy">
                    Tax year
                  </label>
                  <select id="tax-fy" className={cx(inputClass, "w-auto")} value={st.fy} onChange={(e) => setFy(e.target.value)}>
                    {[current, previousFy(current)].map((y) => (
                      <option key={y} value={y}>
                        FY {y}
                      </option>
                    ))}
                  </select>
                </>
              )
            }
          />
          {st.salary_source === "estimated" && (
            <Alert tone="warn">
              Salary estimated from take-home credits ({inr(st.salary_monthly_credit ?? 0)} a month). Gross salary is higher: enter it below for an
              accurate comparison.
            </Alert>
          )}
          <div className="my-4">
            <SalaryForm key={st.fy} st={st} onSaved={setSt} />
          </div>
          {st.comparison ? <RegimeCompare c={st.comparison} /> : <p className="text-sm text-muted">Enter your gross salary to compare the regimes.</p>}
        </Card>
        <Card className="lg:col-span-2">
          <CardHeader title="Deductions" subtitle="Count in the old regime only" icon={ShieldCheck} />
          {s80c && (
            <div className="mb-4">
              <div className="mb-1 flex justify-between text-xs text-muted">
                <span>80C: {inr(s80c.claimed)}</span>
                <span>limit {inr(s80c.limit)}</span>
              </div>
              <Progress value={(Number(s80c.allowed) / Number(s80c.limit)) * 100} tone="good" />
            </div>
          )}
          {others.map((s) => (
            <div key={s.section} className="mb-3">
              <div className="mb-1 flex justify-between text-xs text-muted">
                <span>{SECTION_NAMES[s.section]}: {inr(s.claimed)}</span>
                <span>limit {inr(s.limit)}</span>
              </div>
              <Progress value={(Number(s.allowed) / Number(s.limit)) * 100} tone="good" />
            </div>
          ))}
          {st.items.length > 0 ? (
            <ul className="divide-y divide-border">
              {st.items.map((i) => (
                <ItemRow key={i.id ?? i.key} item={i} onRemove={() => void remove(i)} />
              ))}
            </ul>
          ) : (
            <p className="text-sm text-muted">No deductions found yet this year.</p>
          )}
          {st.excluded.length > 0 && (
            <div className="mt-3 text-xs text-muted">
              Ruled out:{" "}
              {st.excluded.map((i) => (
                <button key={i.key} type="button" onClick={() => void restore(i)} className="mr-2 inline-flex items-center gap-1 hover:text-foreground">
                  <Undo2 className="h-3 w-3" aria-hidden /> {i.label} ({inr(i.amount)})
                </button>
              ))}
            </div>
          )}
          <AddDeduction fy={st.fy} onAdded={() => void load()} />
        </Card>
      </div>
      <ul className="-mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted">
        {st.notes.map((n) => (
          <li key={n}>{sentence(n)}</li>
        ))}
      </ul>
    </>
  );
}

/** Chat card for tax_saver_status and compare_regimes. */
export function TaxSaverCard({ ui }: { ui: Record<string, unknown> }) {
  const c = ui.comparison as Partial<Comparison> | null;
  const s = (ui.summary ?? {}) as Partial<TaxStatus>;
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        {s.used_80c !== undefined && <StatTile title="80C used" value={inr(s.used_80c)} icon={ShieldCheck} secondary={{ left: inr(s.left_80c ?? 0) }} />}
        {c?.old && c?.new && (
          <StatTile
            title={c.better === "same" ? "Both regimes" : `${c.better} regime costs less`}
            value={c.better === "same" ? inr(c.old.tax ?? 0) : inr(c.saving ?? 0)}
            tone="good"
            icon={Scale}
            secondary={{ old: inr(c.old.tax ?? 0), new: inr(c.new.tax ?? 0) }}
          />
        )}
      </div>
      <Link href="/tax" className="text-xs font-medium text-brand hover:underline">
        Open tax →
      </Link>
    </div>
  );
}
