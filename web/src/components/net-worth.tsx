"use client";

import { Landmark, Pencil, Plus, TrendingUp, Wallet, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { LineChart, StatTile } from "@/components/charts";
import { AllocationBar, date, signedInr } from "@/components/portfolio";
import { Alert, Button, Card, CardHeader, PageHeader, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

/** Net worth (ADR-0020): what you own minus what you owe, by asset class and over time. */

type Side = "asset" | "liability";
type Line = {
  id: string | null;
  side: Side;
  kind: string;
  kind_label: string;
  name: string;
  asset_class: string | null;
  value: string;
  entered: string | null;
  as_of: string | null;
  rate_pct: string | null;
  emi: string | null;
  emi_day: number | null;
  account_id: string | null;
  method: string;
  months_left: number | null;
};
type Slice = { key: string; label: string; value: string; pct: string };
type Point = { month: string; assets: string; liabilities: string; net_worth: string };
type Status = {
  as_of: string;
  net_worth: string;
  assets: string;
  liabilities: string;
  mutual_funds: string;
  change_12m: string | null;
  change_12m_pct: string | null;
  debt_to_assets_pct: string | null;
  monthly_emi: string;
  lines: Line[];
  allocation: Slice[];
  trend: Point[];
  notes: string[];
};
type Account = { id: string; name: string };

const ASSET_KINDS: Record<string, string> = {
  bank: "Bank balance",
  fd: "Fixed deposit",
  ppf: "PPF",
  epf: "EPF",
  nps: "NPS",
  stocks: "Stocks",
  gold: "Gold",
  property: "Property",
  other_asset: "Other asset",
};
const LIABILITY_KINDS: Record<string, string> = {
  home_loan: "Home loan",
  car_loan: "Car loan",
  personal_loan: "Personal loan",
  education_loan: "Education loan",
  credit_card: "Credit card",
  other_loan: "Other loan",
};
const RATED = new Set(["fd", "ppf", "epf", "home_loan", "car_loan", "personal_loan", "education_loan", "other_loan"]);
const CLASS_COLORS: Record<string, string> = {
  Equity: "var(--series-1)",
  Debt: "var(--series-2)",
  Hybrid: "var(--good)",
  Gold: "var(--warn)",
  Cash: "var(--brand-strong)",
  "Real estate": "var(--critical)",
  Other: "var(--muted)",
};
const monthLabel = (m: string) => new Date(`${m}-01T00:00:00`).toLocaleDateString("en-IN", { month: "short", year: "2-digit" });
function detail(l: Line): string {
  if (l.kind === "mutual_funds") return "Latest NAV, from your portfolio";
  const parts: string[] = [];
  if (l.kind === "bank") parts.push(l.account_id ? "Follows the account's transactions" : "As entered");
  if (l.rate_pct) parts.push(`${Number(l.rate_pct)}% a year`);
  if (l.side === "liability" && l.emi) parts.push(l.emi_day ? `EMI ${inr(l.emi)} on day ${l.emi_day}` : `EMI ${inr(l.emi)}`);
  if (l.months_left) parts.push(`${l.months_left} EMIs left`);
  if (l.as_of && l.entered) parts.push(`${inr(l.entered)} on ${date(l.as_of)}`);
  return parts.join(" · ");
}
const sentence = (n: string) => `${n.charAt(0).toUpperCase()}${n.slice(1)}.`;

type Draft = { side: Side; kind: string; name: string; amount: string; as_of: string; rate_pct: string; emi: string; emi_day: string; account_id: string };
const emptyDraft = (side: Side): Draft => ({
  side,
  kind: side === "asset" ? "fd" : "home_loan",
  name: "",
  amount: "",
  as_of: "",
  rate_pct: "",
  emi: "",
  emi_day: "",
  account_id: "",
});
const fromLine = (l: Line): Draft => ({
  side: l.side,
  kind: l.kind,
  name: l.name,
  amount: String(Number(l.entered ?? l.value)),
  as_of: l.as_of ?? "",
  rate_pct: l.rate_pct ? String(Number(l.rate_pct)) : "",
  emi: l.emi ? String(Number(l.emi)) : "",
  emi_day: l.emi_day ? String(l.emi_day) : "",
  account_id: l.account_id ?? "",
});

function ItemForm({ initial, id, accounts, onDone, onCancel }: { initial: Draft; id: string | null; accounts: Account[]; onDone: () => void; onCancel: () => void }) {
  const [d, setD] = useState<Draft>(initial);
  const [error, setError] = useState<string | null>(null);
  const set = (k: keyof Draft) => (e: React.ChangeEvent<HTMLInputElement | HTMLSelectElement>) => setD({ ...d, [k]: e.target.value });
  const kinds = d.side === "asset" ? ASSET_KINDS : LIABILITY_KINDS;
  const save = async (e: React.FormEvent) => {
    e.preventDefault();
    const body = {
      side: d.side,
      kind: d.kind,
      name: d.name.trim(),
      amount: Number(d.amount),
      as_of: d.as_of || null,
      rate_pct: RATED.has(d.kind) && d.rate_pct ? Number(d.rate_pct) : null,
      emi: d.side === "liability" && d.emi ? Number(d.emi) : null,
      emi_day: d.side === "liability" && d.emi && d.emi_day ? Number(d.emi_day) : null,
      account_id: d.kind === "bank" && d.account_id ? d.account_id : null,
    };
    try {
      await postJson(id ? `/net-worth/items/${id}` : "/net-worth/items", body, id ? "PUT" : "POST");
      onDone();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    }
  };
  return (
    <form onSubmit={save} className="mt-3 grid gap-2 rounded-xl border border-border p-3 sm:grid-cols-2" aria-label={id ? "Edit item" : d.side === "asset" ? "Add asset" : "Add liability"}>
      <select aria-label="Type" className={inputClass} value={d.kind} onChange={set("kind")}>
        {Object.entries(kinds).map(([k, label]) => (
          <option key={k} value={k}>
            {label}
          </option>
        ))}
      </select>
      <input aria-label="Name" className={inputClass} placeholder={d.side === "asset" ? "e.g. SBI FD" : "e.g. Home loan"} value={d.name} onChange={set("name")} required />
      <input
        aria-label={d.side === "asset" ? "Value" : "Outstanding"}
        className={inputClass}
        inputMode="numeric"
        placeholder={d.side === "asset" ? "₹ value" : "₹ outstanding"}
        value={d.amount}
        onChange={(e) => setD({ ...d, amount: e.target.value.replace(/[^\d.]/g, "") })}
        required
      />
      <label className="flex items-center gap-2 text-xs text-muted">
        as of
        <input aria-label="As of" type="date" className={cx(inputClass, "flex-1")} value={d.as_of} onChange={set("as_of")} />
      </label>
      {RATED.has(d.kind) && (
        <input aria-label="Interest rate" className={inputClass} inputMode="decimal" placeholder="Rate % a year" value={d.rate_pct} onChange={set("rate_pct")} />
      )}
      {d.side === "liability" && (
        <input aria-label="EMI" className={inputClass} inputMode="numeric" placeholder="₹ EMI a month" value={d.emi} onChange={set("emi")} />
      )}
      {d.side === "liability" && d.emi && (
        <input
          aria-label="EMI day"
          className={inputClass}
          type="number"
          min={1}
          max={31}
          placeholder="EMI debited on day (1–31)"
          value={d.emi_day}
          onChange={set("emi_day")}
        />
      )}
      {d.kind === "bank" && accounts.length > 0 && (
        <select aria-label="Linked account" className={inputClass} value={d.account_id} onChange={set("account_id")}>
          <option value="">Not linked (stays as entered)</option>
          {accounts.map((a) => (
            <option key={a.id} value={a.id}>
              Follow {a.name} transactions
            </option>
          ))}
        </select>
      )}
      <div className="flex items-center gap-2 sm:col-span-2">
        <Button type="submit" size="sm" disabled={!d.name.trim() || d.amount === ""}>
          {id ? "Save" : "Add"}
        </Button>
        <Button type="button" size="sm" variant="ghost" onClick={onCancel}>
          Cancel
        </Button>
        {error && <span className="text-xs text-critical">{error}</span>}
      </div>
    </form>
  );
}

function ItemList({ side, st, accounts, reload }: { side: Side; st: Status; accounts: Account[]; reload: () => void }) {
  const [editing, setEditing] = useState<string | "new" | null>(null);
  const lines = st.lines.filter((l) => l.side === side);
  const total = side === "asset" ? st.assets : st.liabilities;
  const remove = async (l: Line) => {
    if (!l.id || !window.confirm(`Remove ${l.name}?`)) return;
    await api(`/net-worth/items/${l.id}`, { method: "DELETE" });
    reload();
  };
  const done = () => {
    setEditing(null);
    reload();
  };
  return (
    <Card>
      <CardHeader
        title={side === "asset" ? "What you own" : "What you owe"}
        subtitle={`${inr(total)} in all`}
        icon={side === "asset" ? Wallet : Landmark}
        action={
          editing === null && (
            <Button size="sm" variant="secondary" onClick={() => setEditing("new")}>
              <Plus className="h-4 w-4" aria-hidden /> {side === "asset" ? "Add asset" : "Add loan"}
            </Button>
          )
        }
      />
      {editing === "new" && <ItemForm initial={emptyDraft(side)} id={null} accounts={accounts} onDone={done} onCancel={() => setEditing(null)} />}
      {lines.length === 0 && editing === null && <p className="text-sm text-muted">{side === "asset" ? "Nothing recorded yet." : "No loans recorded. Nice."}</p>}
      <ul className="divide-y divide-border">
        {lines.map((l) => (
          <li key={l.id ?? l.kind} className="py-2.5">
            <div className="flex items-center justify-between gap-3">
              <div className="min-w-0">
                <div className="text-sm font-medium">
                  {l.kind === "mutual_funds" ? (
                    <Link href="/portfolio" className="hover:underline">
                      Mutual funds
                    </Link>
                  ) : (
                    l.name
                  )}{" "}
                  <span className="ml-1 text-xs font-normal text-muted">{l.kind === "mutual_funds" ? l.name : l.kind_label}</span>
                </div>
                <div className="text-xs text-muted">{detail(l)}</div>
              </div>
              <div className="flex items-center gap-1">
                <span className="mr-1 tabular text-sm font-medium">{inr(l.value)}</span>
                {l.id && (
                  <>
                    <button type="button" onClick={() => setEditing(l.id)} className="rounded p-1 text-muted hover:bg-panel hover:text-foreground" aria-label={`Edit ${l.name}`}>
                      <Pencil className="h-3.5 w-3.5" aria-hidden />
                    </button>
                    <button type="button" onClick={() => void remove(l)} className="rounded p-1 text-muted hover:bg-panel hover:text-foreground" aria-label={`Remove ${l.name}`}>
                      <X className="h-3.5 w-3.5" aria-hidden />
                    </button>
                  </>
                )}
              </div>
            </div>
            {editing === l.id && l.id && <ItemForm initial={fromLine(l)} id={l.id} accounts={accounts} onDone={done} onCancel={() => setEditing(null)} />}
          </li>
        ))}
      </ul>
    </Card>
  );
}

export function NetWorthView() {
  const [st, setSt] = useState<Status | null>(null);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const [s, a] = await Promise.all([api<Status>("/net-worth"), api<Account[]>("/accounts").catch(() => [])]);
      setSt(s);
      setAccounts(a);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load your net worth");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- data load
    void load();
  }, [load]);

  return (
    <div className="flex flex-col gap-6">
      <PageHeader title="Net worth" subtitle="Everything you own minus everything you owe. Funds update from your portfolio; add the rest once and FinPilot keeps it current. Ask in chat: “what's my net worth?”" />
      {error && <Alert tone="critical">{error}</Alert>}
      {st && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile title="Net worth" value={inr(st.net_worth)} icon={TrendingUp} secondary={{ "as of": date(st.as_of) }} />
            <StatTile title="Assets" value={inr(st.assets)} icon={Wallet} secondary={{ "mutual funds": inr(st.mutual_funds) }} />
            <StatTile
              title="Liabilities"
              value={inr(st.liabilities)}
              icon={Landmark}
              secondary={{ ...(st.debt_to_assets_pct ? { "of assets": `${st.debt_to_assets_pct}%` } : {}), ...(Number(st.monthly_emi) ? { "EMIs a month": inr(st.monthly_emi) } : {}) }}
            />
            <StatTile
              title="Last 12 months"
              value={st.change_12m === null ? "—" : signedInr(st.change_12m)}
              tone={st.change_12m === null ? undefined : Number(st.change_12m) >= 0 ? "good" : "critical"}
              icon={TrendingUp}
              secondary={st.change_12m_pct ? { change: `${st.change_12m_pct}%` } : { since: "tracking started" }}
            />
          </div>
          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader title="Net worth over time" subtitle="Month-end snapshots" icon={TrendingUp} />
              {st.trend.length > 1 ? (
                <LineChart
                  title="Net worth over time"
                  hideTitle
                  zeroLine
                  series={[
                    { name: "Net worth", points: st.trend.map((p) => [monthLabel(p.month), Number(p.net_worth)]) },
                    { name: "Liabilities", points: st.trend.map((p) => [monthLabel(p.month), Number(p.liabilities)]) },
                  ]}
                />
              ) : (
                <p className="text-sm text-muted">The trend fills in month by month as you come back.</p>
              )}
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="Where it sits" subtitle="Assets by class, funds split by type" icon={Wallet} />
              {st.allocation.length ? (
                <AllocationBar colors={CLASS_COLORS} slices={st.allocation.map((a) => ({ label: a.label, value: Number(a.value), pct: Number(a.pct) }))} />
              ) : (
                <p className="text-sm text-muted">Add an asset to see the split.</p>
              )}
            </Card>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <ItemList side="asset" st={st} accounts={accounts} reload={() => void load()} />
            <ItemList side="liability" st={st} accounts={accounts} reload={() => void load()} />
          </div>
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

/** Chat card for net_worth_status. */
export function NetWorthCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Status>;
  const trend = (ui.trend ?? []) as Point[];
  const allocation = (ui.allocation ?? []) as { label: string; value: string; pct: string }[];
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Net worth" value={inr(s.net_worth ?? 0)} icon={TrendingUp} secondary={{ assets: inr(s.assets ?? 0), owed: inr(s.liabilities ?? 0) }} />
        {s.change_12m !== undefined && s.change_12m !== null && (
          <StatTile title="Last 12 months" value={signedInr(s.change_12m)} tone={Number(s.change_12m) >= 0 ? "good" : "critical"} icon={TrendingUp} />
        )}
      </div>
      {trend.length > 1 && <LineChart title="Net worth" points={trend.map((p) => [monthLabel(p.month), Number(p.net_worth)])} />}
      {allocation.length > 0 && <AllocationBar colors={CLASS_COLORS} slices={allocation.map((a) => ({ label: a.label, value: Number(a.value), pct: Number(a.pct) }))} />}
      <Link href="/net-worth" className="text-xs font-medium text-brand hover:underline">
        Open net worth →
      </Link>
    </div>
  );
}
