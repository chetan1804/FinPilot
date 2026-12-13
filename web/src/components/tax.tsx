"use client";

import { CalendarClock, Download, FileSpreadsheet, Leaf, Percent, ReceiptIndianRupee, Scissors, TrendingUp } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DataTable, StatTile } from "@/components/charts";
import { TaxSaverSection } from "@/components/tax-saver";
import { date, shortName, signedInr, tone } from "@/components/portfolio";
import { Alert, Badge, Card, CardHeader, EmptyState, PageHeader, Progress, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

/** Capital gains and tax harvesting on mutual funds (ADR-0018). */

type Sale = {
  isin?: string;
  scheme_name: string;
  tax_class: "equity" | "debt" | "other";
  bought_on: string | null;
  sold_on: string;
  units: string;
  cost: string;
  proceeds: string;
  gain: string;
  term: "short" | "long";
  rate: string;
};
type Bucket = { term: "short" | "long"; group: "equity" | "non_equity"; rate: string; amount: string };
type Row112A = { isin: string; scheme_name: string; units: string; sale_value: string; actual_cost: string; fmv_2018: string | null; cost: string; gain: string };
type Period = { label: string; stcg_equity: string; ltcg_equity: string; stcg_slab: string; ltcg_other: string };
type Gains = {
  fy: string;
  slab_rate_pct: string;
  stcg_equity: string;
  ltcg_equity: string;
  stcg_slab: string;
  ltcg_other: string;
  st_losses: string;
  lt_losses: string;
  ltcg_exemption: string;
  exemption_used: string;
  exemption_left: string;
  taxable: Bucket[];
  estimated_tax: string;
  realised: Sale[];
  schedule_112a: Row112A[];
  periods: Period[];
  available_years: string[];
  notes: string[];
};
type Step = { isin?: string; scheme_name: string; units: string; amount: string; gain: string };
type Fund = {
  isin?: string;
  scheme_name: string;
  tax_class: "equity" | "debt" | "other";
  value: string;
  lt_value: string;
  lt_gain: string;
  st_value: string;
  st_gain: string;
  locked_value: string;
  unlocks_on: string | null;
  next_long_term_on: string | null;
  next_long_term_gain: string | null;
};
type Harvest = {
  fy: string;
  as_of: string;
  ltcg_exemption: string;
  realised_ltcg: string;
  room: string;
  steps: Step[];
  total_gain: string;
  tax_avoided: string;
  unrealised: Fund[];
  notes: string[];
};

const SLABS = [0, 5, 10, 15, 20, 30];
const CLASS_LABEL: Record<Fund["tax_class"], string> = { equity: "Equity", debt: "Debt", other: "Other" };
const units = (v: string) => Number(v).toLocaleString("en-IN", { maximumFractionDigits: 3 });

function HarvestSteps({ steps }: { steps: Step[] }) {
  return (
    <ul className="flex flex-col gap-2">
      {steps.map((s) => (
        <li key={s.scheme_name} className="flex flex-wrap items-baseline justify-between gap-2 rounded-xl border border-border bg-panel/50 px-3 py-2">
          <span className="min-w-0 text-sm font-medium">{shortName(s.scheme_name)}</span>
          <span className="text-sm text-muted">
            sell <span className="tabular text-foreground">{units(s.units)}</span> units (≈ {inr(s.amount)}) → books{" "}
            <span className="tabular text-good">{inr(s.gain)}</span> long-term gain
          </span>
        </li>
      ))}
    </ul>
  );
}

function HarvestCard({ h }: { h: Harvest }) {
  const used = Number(h.ltcg_exemption) ? (Number(h.realised_ltcg) / Number(h.ltcg_exemption)) * 100 : 0;
  return (
    <Card>
      <CardHeader
        title="Tax harvesting"
        subtitle={`Long-term equity gains up to ${inr(h.ltcg_exemption)} a year are tax-free (FY ${h.fy})`}
        icon={Scissors}
      />
      <div className="mb-1 flex justify-between text-xs text-muted">
        <span>Booked this year: {inr(h.realised_ltcg)}</span>
        <span>Left: {inr(h.room)}</span>
      </div>
      <Progress value={used} tone={used >= 100 ? "warn" : "good"} />
      <div className="mt-5">
        {h.steps.length > 0 ? (
          <>
            <p className="mb-3 text-sm">
              You can book <span className="font-semibold tabular text-good">{inr(h.total_gain)}</span> of long-term gain tax-free now. Booked
              later with no exemption left, it would cost about <span className="font-semibold tabular">{inr(h.tax_avoided)}</span> in tax.
            </p>
            <HarvestSteps steps={h.steps} />
          </>
        ) : (
          <p className="text-sm text-muted">{Number(h.room) > 0 ? "No long-term equity gains to book right now." : "This year's exemption is used up."}</p>
        )}
      </div>
      <ul className="mt-4 list-disc space-y-0.5 pl-5 text-xs text-muted">
        {h.notes.map((n) => (
          <li key={n}>{n.charAt(0).toUpperCase() + n.slice(1)}.</li>
        ))}
      </ul>
    </Card>
  );
}

function UnrealisedTable({ funds }: { funds: Fund[] }) {
  return (
    <div className="overflow-x-auto">
      <table className="w-full min-w-[640px] text-sm">
        <thead>
          <tr className="border-b border-border text-left text-xs text-muted">
            <th className="px-2 py-1.5 font-medium">Fund</th>
            <th className="px-2 py-1.5 text-right font-medium">Long-term value</th>
            <th className="px-2 py-1.5 text-right font-medium">Long-term gain</th>
            <th className="px-2 py-1.5 text-right font-medium">Short-term value</th>
            <th className="px-2 py-1.5 text-right font-medium">Short-term gain</th>
            <th className="px-2 py-1.5 font-medium">Next turns long term</th>
          </tr>
        </thead>
        <tbody>
          {funds.map((f) => (
            <tr key={f.scheme_name} className="border-b border-border/60 last:border-0">
              <td className="px-2 py-2">
                <div className="font-medium">{shortName(f.scheme_name)}</div>
                <div className="mt-0.5 flex flex-wrap items-center gap-1.5">
                  <Badge tone={f.tax_class === "equity" ? "brand" : "neutral"}>{CLASS_LABEL[f.tax_class]}</Badge>
                  {Number(f.locked_value) > 0 && (
                    <Badge tone="warn">
                      {inr(f.locked_value)} locked{f.unlocks_on ? ` · next unlocks ${date(f.unlocks_on)}` : ""}
                    </Badge>
                  )}
                </div>
              </td>
              <td className="px-2 py-2 text-right tabular">{inr(f.lt_value)}</td>
              <td className={cx("px-2 py-2 text-right tabular", tone(f.lt_gain) === "good" && "text-good", tone(f.lt_gain) === "critical" && "text-critical")}>
                {signedInr(f.lt_gain)}
              </td>
              <td className="px-2 py-2 text-right tabular">{inr(f.st_value)}</td>
              <td className={cx("px-2 py-2 text-right tabular", tone(f.st_gain) === "good" && "text-good", tone(f.st_gain) === "critical" && "text-critical")}>
                {signedInr(f.st_gain)}
              </td>
              <td className="px-2 py-2 text-xs text-muted">
                {f.next_long_term_on ? (
                  <>
                    <div className="whitespace-nowrap text-foreground">{date(f.next_long_term_on)}</div>
                    <div className="whitespace-nowrap tabular">{signedInr(f.next_long_term_gain)} gain</div>
                  </>
                ) : f.tax_class === "debt" && Number(f.lt_value) === 0 ? (
                  "taxed at slab"
                ) : (
                  "—"
                )}
              </td>
            </tr>
          ))}
        </tbody>
      </table>
    </div>
  );
}

/** The year's sales laid out as the ITR asks for them (ADR-0026). */
function ItrSection({ g }: { g: Gains }) {
  const anyPeriod = g.periods.some((p) => [p.stcg_equity, p.ltcg_equity, p.stcg_slab, p.ltcg_other].some((v) => Number(v) !== 0));
  return (
    <Card>
      <CardHeader
        title="For your ITR"
        subtitle={`FY ${g.fy}: Schedule 112A and Schedule CG by period. An estimate to check against your statements before filing.`}
        icon={FileSpreadsheet}
        action={
          <a href={`/api/backend/portfolio/capital-gains.csv?fy=${g.fy}`} download className="inline-flex items-center gap-1.5 rounded-lg border border-border bg-card px-3 py-1.5 text-xs font-medium hover:bg-panel">
            <Download className="h-3.5 w-3.5" aria-hidden /> Download CSV
          </a>
        }
      />
      {g.schedule_112a.length > 0 ? (
        <DataTable
          title="Schedule 112A (long-term equity)"
          columns={["fund", "units", "sale value", "actual cost", "31 Jan 2018 value", "cost used", "gain"]}
          rows={g.schedule_112a.map((r) => [shortName(r.scheme_name), units(r.units), inr(r.sale_value), inr(r.actual_cost), r.fmv_2018 === null ? "—" : inr(r.fmv_2018), inr(r.cost), signedInr(r.gain)])}
        />
      ) : (
        <p className="text-sm text-muted">No long-term equity sales in FY {g.fy}, so Schedule 112A has no lines.</p>
      )}
      {anyPeriod && (
        <div className="mt-5">
          <DataTable
            title="Gains by period (Schedule CG)"
            columns={["period", "STCG equity 111A", "LTCG equity 112A", "STCG at slab", "LTCG other 112"]}
            rows={g.periods.map((p) => [p.label, signedInr(p.stcg_equity), signedInr(p.ltcg_equity), signedInr(p.stcg_slab), signedInr(p.ltcg_other)])}
          />
          <p className="mt-2 text-xs text-muted">Net within each kind and before setting off losses. The ITR uses these periods for interest on advance tax.</p>
        </div>
      )}
    </Card>
  );
}

function GainsSection({ g, fy, setFy, slab, setSlab }: { g: Gains; fy: string; setFy: (v: string) => void; slab: number; setSlab: (v: number) => void }) {
  return (
    <Card>
      <CardHeader
        title="Capital gains"
        subtitle="Realised on fund sales, matched first in, first out"
        icon={ReceiptIndianRupee}
        action={
          <div className="flex gap-2">
            <label className="sr-only" htmlFor="fy">
              Financial year
            </label>
            <select id="fy" className={cx(inputClass, "w-auto")} value={fy} onChange={(e) => setFy(e.target.value)}>
              {g.available_years.map((y) => (
                <option key={y} value={y}>
                  FY {y}
                </option>
              ))}
            </select>
            <label className="sr-only" htmlFor="slab">
              Your slab rate
            </label>
            <select id="slab" className={cx(inputClass, "w-auto")} value={slab} onChange={(e) => setSlab(Number(e.target.value))}>
              {SLABS.map((s) => (
                <option key={s} value={s}>
                  {s}% slab
                </option>
              ))}
            </select>
          </div>
        }
      />
      <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
        <StatTile title="Equity LTCG" value={signedInr(g.ltcg_equity)} icon={TrendingUp} secondary={{ exemption: `${inr(g.exemption_used)} of ${inr(g.ltcg_exemption)}` }} />
        <StatTile title="Equity STCG" value={signedInr(g.stcg_equity)} icon={CalendarClock} secondary={{ rate: "20%" }} />
        <StatTile title="Debt & other" value={signedInr(Number(g.stcg_slab) + Number(g.ltcg_other))} icon={Leaf} secondary={{ "at slab": signedInr(g.stcg_slab) }} />
        <StatTile title="Estimated tax" value={inr(g.estimated_tax)} icon={Percent} secondary={{ "before cess": `slab ${Number(g.slab_rate_pct)}%` }} />
      </div>
      {g.realised.length > 0 ? (
        <div className="mt-5">
          <DataTable
            title="Sales"
            columns={["fund", "bought", "sold", "units", "gain", "term", "rate"]}
            rows={g.realised.map((s) => [shortName(s.scheme_name), date(s.bought_on), date(s.sold_on), units(s.units), signedInr(s.gain), s.term, s.rate])}
          />
        </div>
      ) : (
        <p className="mt-5 text-sm text-muted">No fund sales in FY {g.fy}.</p>
      )}
      <ul className="mt-4 list-disc space-y-0.5 pl-5 text-xs text-muted">
        {g.notes.map((n) => (
          <li key={n}>{n.charAt(0).toUpperCase() + n.slice(1)}.</li>
        ))}
      </ul>
    </Card>
  );
}

export function TaxView() {
  const [fy, setFy] = useState<string | null>(null);
  const [slab, setSlab] = useState(30);
  const [gains, setGains] = useState<Gains | null>(null);
  const [harvest, setHarvest] = useState<Harvest | null>(null);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const q = new URLSearchParams({ slab_rate_pct: String(slab), ...(fy ? { fy } : {}) });
      const [g, h] = await Promise.all([api<Gains>(`/portfolio/capital-gains?${q}`), api<Harvest>("/portfolio/tax-harvest")]);
      setGains(g);
      setHarvest(h);
      setError(null);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not load your capital gains");
    }
  }, [fy, slab]);

  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- data load on filter change
    void load();
  }, [load]);

  const empty = harvest !== null && harvest.unrealised.length === 0 && (gains?.realised.length ?? 0) === 0;
  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="Tax"
        subtitle="Your income tax for the year: deductions, 80C left, old vs new regime, and capital gains on your funds. Ask in chat: “how much 80C do I have left?”"
      />
      <TaxSaverSection />
      <h2 className="mt-2 text-lg font-semibold tracking-tight">Mutual fund capital gains</h2>
      {error && <Alert tone="critical">{error}</Alert>}
      {gains === null && !error && (
        <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
          {[0, 1, 2, 3].map((i) => (
            <Skeleton key={i} className="h-28 rounded-2xl" />
          ))}
        </div>
      )}
      {empty && (
        <Card>
          <EmptyState icon={ReceiptIndianRupee} title="No mutual funds yet">
            <Link href="/portfolio" className="text-brand hover:underline">
              Import a CAS statement
            </Link>{" "}
            to see your capital gains and tax-harvesting room.
          </EmptyState>
        </Card>
      )}
      {!empty && harvest && <HarvestCard h={harvest} />}
      {!empty && gains && <GainsSection g={gains} fy={fy ?? gains.fy} setFy={setFy} slab={slab} setSlab={setSlab} />}
      {!empty && gains && <ItrSection g={gains} />}
      {!empty && harvest && harvest.unrealised.length > 0 && (
        <Card>
          <CardHeader title="Gains you hold" subtitle={`At the latest NAVs · equity is long term after 12 months`} icon={CalendarClock} />
          <UnrealisedTable funds={harvest.unrealised} />
        </Card>
      )}
      <p className="text-xs text-muted">
        Rules for resident individuals after Budget 2024: equity STCG 20%, LTCG 12.5% above ₹1.25 lakh a year; debt funds bought from
        April 2023 at your slab. An estimate, not tax advice: surcharge, cess, grandfathering, exit loads and losses carried forward
        from earlier years are not included.
      </p>
    </div>
  );
}

/** Chat cards for the capital_gains and tax_harvest tools. */
export function CapitalGainsCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Gains>;
  const sales = (ui.sales as Sale[]) ?? [];
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Equity LTCG" value={signedInr(s.ltcg_equity ?? null)} icon={TrendingUp} secondary={{ "exemption left": inr(s.exemption_left ?? 0) }} />
        <StatTile title="Estimated tax" value={inr(s.estimated_tax ?? 0)} icon={Percent} secondary={{ "equity STCG": signedInr(s.stcg_equity ?? null) }} />
      </div>
      {sales.length > 0 && (
        <DataTable
          title="Sales"
          columns={["fund", "sold", "gain", "term"]}
          rows={sales.slice(0, 8).map((x) => [shortName(x.scheme_name), date(x.sold_on), signedInr(x.gain), x.term])}
        />
      )}
      <Link href="/tax" className="text-xs font-medium text-brand hover:underline">
        Open tax →
      </Link>
    </div>
  );
}

export function TaxHarvestCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Harvest>;
  const steps = (ui.steps as Step[]) ?? [];
  return (
    <div className="flex flex-col gap-4">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Tax-free room left" value={inr(s.room ?? 0)} icon={Scissors} secondary={{ "booked this year": inr(s.realised_ltcg ?? 0) }} />
        <StatTile title="Bookable now" value={inr(s.total_gain ?? 0)} tone="good" icon={Leaf} secondary={{ "tax avoided": inr(s.tax_avoided ?? 0) }} />
      </div>
      {steps.length > 0 && <HarvestSteps steps={steps} />}
      <Link href="/tax" className="text-xs font-medium text-brand hover:underline">
        Open tax →
      </Link>
    </div>
  );
}
