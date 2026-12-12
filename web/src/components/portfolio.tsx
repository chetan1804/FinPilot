"use client";

import {
  ArrowDownRight,
  ArrowUpRight,
  CalendarSync,
  ChartPie,
  Download,
  FileUp,
  Landmark,
  Percent,
  PiggyBank,
  Stethoscope,
  TrendingUp,
  Wallet,
} from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useRef, useState } from "react";

import { DataTable, LineChart, StatTile } from "@/components/charts";
import { Alert, Badge, Button, Card, CardHeader, EmptyState, PageHeader, Skeleton, buttonClass, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

/** Mutual fund portfolio (ADR-0017): imported holdings, returns, allocation and SIPs. */

export type Sip = {
  isin: string;
  scheme_name: string;
  amount: string;
  day_of_month: number;
  start: string;
  last: string;
  instalments: number;
  active: boolean;
};
export type Holding = {
  isin: string;
  scheme_name: string;
  amc: string | null;
  category: string | null;
  asset_class: string;
  plan: string | null;
  folios: string[];
  units: string;
  nav: string | null;
  nav_date: string | null;
  current_value: string;
  invested: string;
  unrealised_gain: string;
  unrealised_gain_pct: string | null;
  realised_gain: string;
  xirr_pct: string | null;
  day_change: string | null;
  avg_holding_days: number;
  weight_pct: string;
  sip: Sip | null;
};
type Slice = { key: string; value: string; pct: string };
type Summary = {
  as_of: string | null;
  current_value: string;
  invested: string;
  unrealised_gain: string;
  unrealised_gain_pct: string | null;
  realised_gain: string;
  xirr_pct: string | null;
  day_change: string | null;
  day_change_pct: string | null;
  holdings_count: number;
  allocation_by_asset: Slice[];
  allocation_by_amc: Slice[];
  holdings: Holding[];
  sips: Sip[];
  monthly_sip_total: string;
  stale_navs: string[];
};
type Point = { month: string; invested: string; value: string };
type Txn = { txn_date: string; txn_type: string; folio: string; amount: string; units: string; nav: string };
type ImportResult = {
  kind: "cas" | "csv";
  rows_imported: number;
  rows_duplicate: number;
  rows_invalid: number;
  errors: { line?: number; error?: string }[];
};

const ASSET_COLORS: Record<string, string> = {
  equity: "var(--series-1)",
  debt: "var(--series-2)",
  hybrid: "var(--good)",
  gold: "var(--warn)",
  other: "var(--muted)",
};
const TXN_LABELS: Record<string, string> = {
  purchase: "Purchase",
  sip: "SIP",
  redemption: "Redemption",
  switch_in: "Switch in",
  switch_out: "Switch out",
  dividend_reinvest: "IDCW reinvest",
  dividend_payout: "IDCW paid",
};

export const pct = (v: string | number | null | undefined, signed = true) => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return `${signed && n > 0 ? "+" : n < 0 ? "−" : ""}${Math.abs(n).toFixed(2)}%`;
};
export const signedInr = (v: string | number | null | undefined) => {
  if (v === null || v === undefined || v === "") return "—";
  const n = Number(v);
  return `${n > 0 ? "+" : n < 0 ? "−" : ""}${inr(Math.abs(n))}`;
};
export const tone = (v: string | number | null | undefined) =>
  v === null || v === undefined || Number(v) === 0 ? undefined : Number(v) > 0 ? "good" : "critical";
export const shortName = (name: string) => name.replace(/\s*\(synthetic\)\s*$/i, "").replace(/ - (Direct|Regular) (Plan )?- ?/i, " · ");
export const date = (iso: string | null) =>
  iso ? new Date(`${iso}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" }) : "—";

function GainText({ value, pctValue }: { value: string | null; pctValue?: string | null }) {
  const t = tone(value);
  return (
    <span className={cx("tabular whitespace-nowrap", t === "good" && "text-good", t === "critical" && "text-critical")}>
      {signedInr(value)}
      {pctValue !== undefined && <span className="ml-1 text-xs">({pct(pctValue)})</span>}
    </span>
  );
}

/** Summary tiles shared by the page and the chat card. */
export function SummaryTiles({ s, compact = false }: { s: Pick<Summary, "current_value" | "invested" | "unrealised_gain" | "unrealised_gain_pct" | "xirr_pct" | "day_change" | "day_change_pct">; compact?: boolean }) {
  return (
    <div className={cx("grid gap-4", compact ? "sm:grid-cols-2" : "sm:grid-cols-2 xl:grid-cols-4")}>
      <StatTile
        title="Current value"
        value={inr(s.current_value)}
        icon={Wallet}
        secondary={s.day_change !== null && s.day_change !== undefined ? { "1-day change": `${signedInr(s.day_change)} (${pct(s.day_change_pct)})` } : undefined}
      />
      <StatTile title="Invested" value={inr(s.invested)} icon={PiggyBank} />
      <StatTile
        title="Total gain"
        value={signedInr(s.unrealised_gain)}
        tone={tone(s.unrealised_gain)}
        icon={Number(s.unrealised_gain) < 0 ? ArrowDownRight : ArrowUpRight}
        secondary={{ "absolute return": pct(s.unrealised_gain_pct) }}
      />
      <StatTile title="XIRR" value={pct(s.xirr_pct)} tone={tone(s.xirr_pct)} icon={Percent} secondary={{ annualised: "after past redemptions" }} />
    </div>
  );
}

/** Stacked bar plus legend: share of value by asset class (or AMC). */
export function AllocationBar({ slices, colors = ASSET_COLORS }: { slices: { label: string; value: number; pct: number }[]; colors?: Record<string, string> }) {
  const palette = ["var(--series-1)", "var(--series-2)", "var(--good)", "var(--warn)", "var(--muted)"];
  const color = (label: string, i: number) => colors[label] ?? palette[i % palette.length];
  return (
    <div>
      <div className="flex h-3 w-full overflow-hidden rounded-full bg-panel" role="img" aria-label={slices.map((s) => `${s.label} ${s.pct.toFixed(1)}%`).join(", ")}>
        {slices.map((s, i) => (
          <div key={s.label} style={{ width: `${s.pct}%`, background: color(s.label, i) }} className="h-full" />
        ))}
      </div>
      <ul className="mt-3 flex flex-col gap-2">
        {slices.map((s, i) => (
          <li key={s.label} className="flex items-center justify-between gap-2 text-sm">
            <span className="inline-flex min-w-0 items-center gap-2">
              <span className="h-2.5 w-2.5 shrink-0 rounded-sm" style={{ background: color(s.label, i) }} aria-hidden />
              <span className="truncate capitalize" title={s.label}>
                {s.label}
              </span>
            </span>
            <span className="shrink-0 tabular">
              {inr(s.value)} <span className="text-xs text-muted">{s.pct.toFixed(1)}%</span>
            </span>
          </li>
        ))}
      </ul>
    </div>
  );
}

function ImportCard({ onImported }: { onImported: () => void }) {
  const [file, setFile] = useState<File | null>(null);
  const [password, setPassword] = useState("");
  const [busy, setBusy] = useState(false);
  const [message, setMessage] = useState<{ tone: "good" | "critical" | "warn"; text: string } | null>(null);
  const input = useRef<HTMLInputElement>(null);
  const isPdf = file?.name.toLowerCase().endsWith(".pdf") ?? false;

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    const body = new FormData();
    body.append("file", file);
    if (isPdf && password) body.append("password", password);
    setBusy(true);
    setMessage(null);
    try {
      const r = await api<ImportResult>("/portfolio/import", { method: "POST", body });
      const parts = [`Imported ${r.rows_imported} transaction${r.rows_imported === 1 ? "" : "s"}`];
      if (r.rows_duplicate) parts.push(`${r.rows_duplicate} already there`);
      if (r.rows_invalid) parts.push(`${r.rows_invalid} skipped (first: line ${r.errors[0]?.line}: ${r.errors[0]?.error})`);
      setMessage({ tone: r.rows_invalid ? "warn" : "good", text: `${parts.join(", ")}.` });
      setFile(null);
      setPassword("");
      if (input.current) input.current.value = "";
      onImported();
    } catch (err) {
      setMessage({ tone: "critical", text: err instanceof ApiError ? err.message : "Import failed" });
    } finally {
      setBusy(false);
    }
  }

  return (
    <Card>
      <CardHeader
        title="Import your mutual funds"
        subtitle="A detailed CAS PDF from CAMS or KFintech covers every fund you hold, or use the CSV template."
        icon={FileUp}
        action={
          <a href="/api/backend/portfolio/template.csv" className="inline-flex items-center gap-1 text-xs font-medium text-brand hover:underline">
            <Download className="h-3.5 w-3.5" aria-hidden /> CSV template
          </a>
        }
      />
      <form onSubmit={submit} className="flex flex-col gap-3 sm:flex-row sm:items-end">
        <label className="flex flex-1 flex-col gap-1 text-xs font-medium text-muted">
          Statement (PDF or CSV)
          <input
            ref={input}
            type="file"
            accept=".pdf,.csv,application/pdf,text/csv"
            onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="text-sm text-foreground file:mr-3 file:rounded-lg file:border-0 file:bg-brand-soft file:px-3 file:py-1.5 file:text-xs file:font-medium file:text-brand"
          />
        </label>
        {isPdf && (
          <label className="flex flex-col gap-1 text-xs font-medium text-muted">
            PDF password
            <input
              type="password"
              autoComplete="off"
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="Set when you requested the CAS"
              className={cx(inputClass, "w-64")}
            />
          </label>
        )}
        <Button type="submit" disabled={!file || busy}>
          {busy ? "Importing…" : "Import"}
        </Button>
      </form>
      {message && (
        <div className="mt-3">
          <Alert tone={message.tone}>{message.text}</Alert>
        </div>
      )}
      <p className="mt-3 text-xs text-muted">
        Re-importing the same statement is safe: transactions already imported are skipped. NAVs refresh daily from AMFI.
      </p>
    </Card>
  );
}

function HoldingsTable({ holdings }: { holdings: Holding[] }) {
  return (
    <div className="-mx-2 overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted">
            <th className="px-2 py-2 font-medium">Fund</th>
            <th className="px-2 py-2 text-right font-medium">Value</th>
            <th className="px-2 py-2 text-right font-medium">Invested</th>
            <th className="px-2 py-2 text-right font-medium">Gain</th>
            <th className="px-2 py-2 text-right font-medium">XIRR</th>
            <th className="px-2 py-2 text-right font-medium">Weight</th>
          </tr>
        </thead>
        <tbody>
          {holdings.map((h) => (
            <tr key={h.isin} className="border-b border-border/60 transition-colors last:border-0 hover:bg-panel/60">
              <td className="px-2 py-2.5">
                <Link href={`/portfolio/${h.isin}`} className="font-medium hover:text-brand hover:underline">
                  {shortName(h.scheme_name)}
                </Link>
                <div className="mt-0.5 flex flex-wrap items-center gap-1.5 text-xs text-muted">
                  <span className="h-2 w-2 rounded-sm" style={{ background: ASSET_COLORS[h.asset_class] ?? ASSET_COLORS.other }} aria-hidden />
                  <span className="capitalize">{h.asset_class}</span>
                  {h.category && <span>· {h.category.replace(/^.*? - /, "")}</span>}
                  {h.sip?.active && <Badge tone="brand">SIP {inr(h.sip.amount)}</Badge>}
                </div>
              </td>
              <td className="px-2 py-2.5 text-right tabular">{inr(h.current_value)}</td>
              <td className="px-2 py-2.5 text-right tabular text-muted">{inr(h.invested)}</td>
              <td className="px-2 py-2.5 text-right">
                <GainText value={h.unrealised_gain} />
                <div className="text-xs text-muted tabular">{pct(h.unrealised_gain_pct)}</div>
              </td>
              <td className={cx("px-2 py-2.5 text-right tabular", tone(h.xirr_pct) === "critical" && "text-critical")}>{pct(h.xirr_pct, false)}</td>
              <td className="px-2 py-2.5 text-right tabular text-muted">{Number(h.weight_pct).toFixed(1)}%</td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

function SipList({ sips, total }: { sips: Sip[]; total: string }) {
  if (!sips.length) return <p className="text-sm text-muted">No SIPs detected in your transactions.</p>;
  return (
    <div>
      <p className="mb-3 text-sm">
        <span className="text-2xl font-semibold tabular">{inr(total)}</span> <span className="text-muted">a month in active SIPs</span>
      </p>
      <ul className="grid gap-x-8 sm:grid-cols-2">
        {sips.map((s) => (
          <li key={s.isin} className="flex items-center justify-between gap-3 border-b border-border/60 py-2.5 text-sm">
            <div className="min-w-0">
              <div className="truncate font-medium">{shortName(s.scheme_name)}</div>
              <div className="text-xs text-muted">
                Day {s.day_of_month} · since {date(s.start)} · {s.instalments} instalments
              </div>
            </div>
            <div className="shrink-0 text-right">
              <div className="tabular">{inr(s.amount)}</div>
              <Badge tone={s.active ? "good" : "neutral"}>{s.active ? "Active" : `Stopped ${date(s.last)}`}</Badge>
            </div>
          </li>
        ))}
      </ul>
    </div>
  );
}

function historySeries(points: Point[]) {
  return [
    { name: "value", points: points.map((p) => [p.month, Number(p.value)] as [string, number]) },
    { name: "invested", points: points.map((p) => [p.month, Number(p.invested)] as [string, number]) },
  ];
}

function PortfolioSkeleton() {
  return (
    <div className="flex flex-col gap-6" role="status" aria-label="Loading your portfolio">
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        {[0, 1, 2, 3].map((i) => (
          <Skeleton key={i} className="h-28 rounded-2xl" />
        ))}
      </div>
      <Skeleton className="h-72 rounded-2xl" />
      <Skeleton className="h-96 rounded-2xl" />
    </div>
  );
}

export function PortfolioView() {
  const [summary, setSummary] = useState<Summary | null>(null);
  const [history, setHistory] = useState<Point[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [showImport, setShowImport] = useState(false);

  const load = useCallback(async () => {
    try {
      const [s, h] = await Promise.all([api<Summary>("/portfolio"), api<{ points: Point[] }>("/portfolio/history")]);
      setSummary(s);
      setHistory(h.points);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load your portfolio");
    }
  }, []);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- initial data load
    void load();
  }, [load]);

  const empty = summary !== null && summary.holdings_count === 0;
  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="Portfolio"
        subtitle={
          summary?.as_of
            ? `Your mutual funds, valued at NAVs of ${date(summary.as_of)}. Ask in chat: “how are my funds doing?”`
            : "Your mutual funds in one place: value, returns, allocation and SIPs."
        }
        action={
          !empty && summary ? (
            <div className="flex gap-2">
              <Link href="/portfolio/health" className={buttonClass("secondary")}>
                <Stethoscope className="h-4 w-4" aria-hidden /> Health check
              </Link>
              <Button variant="secondary" onClick={() => setShowImport((v) => !v)}>
                <FileUp className="h-4 w-4" aria-hidden /> Import statement
              </Button>
            </div>
          ) : undefined
        }
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {(showImport || empty) && (
        <ImportCard
          onImported={() => {
            setShowImport(true); // keep the result message in view once holdings appear
            void load();
          }}
        />
      )}
      {summary === null && !error && <PortfolioSkeleton />}
      {empty && (
        <Card>
          <EmptyState icon={ChartPie} title="No mutual funds yet">
            Import a CAS statement above to see your holdings, XIRR, asset allocation and SIPs.
          </EmptyState>
        </Card>
      )}
      {summary && !empty && (
        <>
          {summary.stale_navs.length > 0 && (
            <Alert tone="warn">
              Some NAVs are more than a week old ({summary.stale_navs.map(shortName).join(", ")}); their values may be out of date.
            </Alert>
          )}
          <SummaryTiles s={summary} />
          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader title="Value vs invested" subtitle="Month-end value against money put in (net of withdrawals)" icon={TrendingUp} />
              {history.length > 1 ? (
                <LineChart series={historySeries(history)} title="Value vs invested" hideTitle />
              ) : (
                <p className="text-sm text-muted">Not enough history yet.</p>
              )}
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="Asset allocation" subtitle={`${summary.holdings_count} funds`} icon={ChartPie} />
              <AllocationBar slices={summary.allocation_by_asset.map((a) => ({ label: a.key, value: Number(a.value), pct: Number(a.pct) }))} />
              <h3 className="mb-2 mt-6 flex items-center gap-1.5 text-xs font-medium text-muted">
                <Landmark className="h-3.5 w-3.5" aria-hidden /> By fund house
              </h3>
              <AllocationBar slices={summary.allocation_by_amc.map((a) => ({ label: a.key, value: Number(a.value), pct: Number(a.pct) }))} colors={{}} />
            </Card>
          </div>
          <Card>
            <CardHeader
              title="Holdings"
              subtitle={`Realised gain on past sales: ${signedInr(summary.realised_gain)}`}
              icon={Wallet}
            />
            <HoldingsTable holdings={summary.holdings} />
          </Card>
          <Card>
            <CardHeader title="SIPs" subtitle="Detected from your transactions" icon={CalendarSync} />
            <SipList sips={summary.sips} total={summary.monthly_sip_total} />
          </Card>
          <p className="text-xs text-muted">
            Values use the latest NAV stored for each fund. Invested is the cost of units still held (first in, first out). XIRR is
            annualised and includes past redemptions. Past returns do not predict future returns; exit loads are not modelled; see Tax for capital gains.
          </p>
        </>
      )}
    </div>
  );
}

export function HoldingView({ isin }: { isin: string }) {
  const [data, setData] = useState<{ holding: Holding; transactions: Txn[]; history: Point[] } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<{ holding: Holding; transactions: Txn[]; history: Point[] }>(`/portfolio/holdings/${encodeURIComponent(isin)}`)
      .then(setData)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not load this fund"));
  }, [isin]);

  if (error) return <Alert tone="critical">{error}</Alert>;
  if (!data) return <PortfolioSkeleton />;
  const h = data.holding;
  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title={shortName(h.scheme_name)}
        subtitle={[h.amc, h.category, h.plan && `${h.plan} plan`, `ISIN ${h.isin}`].filter(Boolean).join(" · ")}
        action={
          <Link href="/portfolio" className="text-sm font-medium text-brand hover:underline">
            ← All holdings
          </Link>
        }
      />
      <SummaryTiles
        s={{ ...h, day_change_pct: h.day_change && Number(h.current_value) ? String((Number(h.day_change) / (Number(h.current_value) - Number(h.day_change))) * 100) : null }}
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile title="Units" value={Number(h.units).toLocaleString("en-IN", { maximumFractionDigits: 3 })} secondary={{ folios: h.folios.join(", ") }} />
        <StatTile title="NAV" value={h.nav ? inr(h.nav, 4) : "—"} secondary={{ "as of": date(h.nav_date) }} />
        <StatTile title="Realised gain" value={signedInr(h.realised_gain)} tone={tone(h.realised_gain)} />
        <StatTile title="Average holding" value={`${Math.round(h.avg_holding_days / 30)} months`} secondary={{ days: String(h.avg_holding_days) }} />
      </div>
      <div className="grid gap-6 lg:grid-cols-3">
        <Card className="lg:col-span-2">
          <CardHeader title="Value vs invested" icon={TrendingUp} />
          {data.history.length > 1 ? (
            <LineChart series={historySeries(data.history)} title="Value vs invested" hideTitle />
          ) : (
            <p className="text-sm text-muted">Not enough history yet.</p>
          )}
        </Card>
        <Card>
          <CardHeader title="SIP" icon={CalendarSync} />
          {h.sip ? <SipList sips={[h.sip]} total={h.sip.active ? h.sip.amount : "0"} /> : <p className="text-sm text-muted">No SIP in this fund.</p>}
        </Card>
      </div>
      <Card>
        <CardHeader title="Transactions" subtitle={`${data.transactions.length} in total, newest first`} />
        <DataTable
          columns={["date", "type", "folio", "amount", "units", "NAV"]}
          rows={data.transactions.map((t) => [
            date(t.txn_date),
            TXN_LABELS[t.txn_type] ?? t.txn_type,
            t.folio,
            inr(t.amount),
            Number(t.units).toFixed(3),
            Number(t.nav).toFixed(4),
          ])}
        />
      </Card>
    </div>
  );
}

/** Chat card for the `portfolio` ui payload. */
export function PortfolioCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Summary;
  const allocation = (ui.allocation as { label: string; value: number; pct: number }[]) ?? [];
  const holdings = (ui.holdings as Holding[]) ?? [];
  return (
    <div className="flex flex-col gap-4">
      <SummaryTiles s={s} compact />
      {allocation.length > 0 && <AllocationBar slices={allocation} />}
      {holdings.length > 0 && (
        <DataTable
          title="Top holdings"
          columns={["fund", "value", "gain %", "XIRR %"]}
          rows={holdings.slice(0, 5).map((h) => [shortName(h.scheme_name), inr(h.current_value), pct(h.unrealised_gain_pct), pct(h.xirr_pct, false)])}
        />
      )}
      <Link href="/portfolio" className="text-xs font-medium text-brand hover:underline">
        Open portfolio →
      </Link>
    </div>
  );
}
