"use client";

import { ArrowLeft, CircleCheck, Layers, Percent, ReceiptIndianRupee, TriangleAlert } from "lucide-react";
import Link from "next/link";
import { useEffect, useState } from "react";

import { StatTile } from "@/components/charts";
import { AllocationBar } from "@/components/portfolio";
import { Alert, Badge, Card, CardHeader, EmptyState, PageHeader, buttonClass, cx } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

/** Portfolio health check (ADR-0021): facts about your funds' costs, overlap and concentration. */

type Finding = { kind: string; severity: "warn" | "info" | "good"; title: string; detail: string; amount: string | null };
type Saving = {
  scheme_name: string;
  direct_scheme_name: string;
  value: string;
  regular_ter_pct: string;
  direct_ter_pct: string;
  cost_per_year: string;
  horizon_years: number;
  assumed_return_pct: string;
  horizon_difference: string;
};
type Overlap = { fund_a: string; fund_b: string; pct: string; common: number };
type Exposure = { holding: string; sector: string | null; value: string; pct: string; funds: number };
type Cost = { scheme_name: string; plan: string | null; value: string; expense_ratio_pct: string | null; cost_per_year: string | null };
export type Health = {
  as_of: string;
  funds_count: number;
  value: string;
  weighted_ter_pct: string | null;
  ter_coverage_pct: string;
  annual_cost: string | null;
  regular_extra_per_year: string;
  holdings_coverage_pct: string;
  findings: Finding[];
  direct_savings: Saving[];
  overlaps: Overlap[];
  top_exposures: Exposure[];
  sectors: { sector: string; value: string; pct: string }[];
  costs: Cost[];
  notes: string[];
};

/** 'Demo Mid Cap Fund - Regular Growth (synthetic)' -> 'Demo Mid Cap Fund (regular plan)'. */
const short = (n: string) => {
  const name = n.replace(/\s*\(synthetic\)/gi, "");
  const m = name.match(/\s*-\s*(direct|regular)(\s+plan)?(\s*-\s*|\s+)(growth|idcw.*|dividend.*)?\s*$/i);
  if (!m || m.index === undefined) return name;
  return `${name.slice(0, m.index)}${m[1].toLowerCase() === "regular" ? " (regular plan)" : ""}`;
};
const sentence = (n: string) => `${n.charAt(0).toUpperCase()}${n.slice(1)}.`;
const TONE = { warn: "warn", info: "brand", good: "good" } as const;
const LABEL = { warn: "look at", info: "note", good: "fine" } as const;

export function FindingRow({ f }: { f: Finding }) {
  const Icon = f.severity === "good" ? CircleCheck : TriangleAlert;
  return (
    <li className="flex gap-3 py-3">
      <Icon className={cx("mt-0.5 h-4 w-4 shrink-0", f.severity === "warn" ? "text-warn" : f.severity === "good" ? "text-good" : "text-brand")} aria-hidden />
      <div className="min-w-0">
        <div className="flex flex-wrap items-center gap-2 text-sm font-medium">
          {f.title.replace(/ \(synthetic\)/g, "")}
          <Badge tone={TONE[f.severity]}>{LABEL[f.severity]}</Badge>
        </div>
        <p className="mt-0.5 text-sm text-muted">{f.detail.replace(/ \(synthetic\)/g, "")}</p>
      </div>
    </li>
  );
}

function OverlapGrid({ overlaps }: { overlaps: Overlap[] }) {
  return (
    <ul className="flex flex-col gap-3">
      {overlaps.map((o) => (
        <li key={`${o.fund_a}|${o.fund_b}`}>
          <div className="mb-1 flex justify-between gap-2 text-sm">
            <span className="min-w-0 truncate">
              {short(o.fund_a)} <span className="text-muted">&</span> {short(o.fund_b)}
            </span>
            <span className="shrink-0 tabular font-medium">{Number(o.pct)}%</span>
          </div>
          <div className="h-2 w-full overflow-hidden rounded-full bg-panel">
            <div className={cx("h-full rounded-full", Number(o.pct) >= 40 ? "bg-warn" : "bg-brand")} style={{ width: `${Math.min(Number(o.pct), 100)}%` }} />
          </div>
          <div className="mt-0.5 text-xs text-muted">{o.common} companies in common</div>
        </li>
      ))}
    </ul>
  );
}

export function PortfolioHealthView() {
  const [h, setH] = useState<Health | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    api<Health>("/portfolio/health")
      .then(setH)
      .catch((e) => setError(e instanceof ApiError ? e.message : "Could not run the health check"));
  }, []);

  const looks = h?.findings.filter((f) => f.severity !== "good").length ?? 0;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Portfolio health check"
        subtitle="What your funds cost, regular plans against the same funds' direct plans, overlap between funds and how much sits in one stock. Facts about your funds, not advice."
        action={
          <Link href="/portfolio" className={buttonClass("secondary")}>
            <ArrowLeft className="h-4 w-4" aria-hidden /> Portfolio
          </Link>
        }
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {h && h.funds_count === 0 && (
        <Card>
          <EmptyState icon={Layers} title="No funds to check">
            Import your CAS statement on the Portfolio page first.
          </EmptyState>
        </Card>
      )}
      {h && h.funds_count > 0 && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 xl:grid-cols-4">
            <StatTile title="Things to look at" value={String(looks)} tone={looks ? undefined : "good"} icon={TriangleAlert} secondary={{ funds: String(h.funds_count) }} />
            <StatTile title="Average expense ratio" value={h.weighted_ter_pct ? `${Number(h.weighted_ter_pct)}%` : "—"} icon={Percent} secondary={{ "a year": inr(h.annual_cost ?? 0) }} />
            <StatTile
              title="Regular plans cost"
              value={Number(h.regular_extra_per_year) ? `${inr(h.regular_extra_per_year)}/yr` : "₹0"}
              tone={Number(h.regular_extra_per_year) ? "critical" : "good"}
              icon={ReceiptIndianRupee}
              secondary={h.direct_savings.length ? { [`over ${h.direct_savings[0].horizon_years} yrs`]: inr(h.direct_savings.reduce((a, d) => a + Number(d.horizon_difference), 0)) } : { plans: "all direct" }}
            />
            <StatTile
              title="Largest single stock"
              value={h.top_exposures[0] ? `${Number(h.top_exposures[0].pct)}%` : "—"}
              icon={Layers}
              secondary={h.top_exposures[0] ? { stock: short(h.top_exposures[0].holding) } : undefined}
            />
          </div>
          <div className="grid gap-6 lg:grid-cols-5">
            <Card className="lg:col-span-3">
              <CardHeader title="Findings" subtitle={`${h.findings.length} from ${h.funds_count} funds`} icon={TriangleAlert} />
              <ul className="-my-3 divide-y divide-border">
                {h.findings.map((f) => (
                  <FindingRow key={f.title} f={f} />
                ))}
              </ul>
            </Card>
            <Card className="lg:col-span-2">
              <CardHeader title="Overlap between funds" subtitle="Share of holdings in common" icon={Layers} />
              {h.overlaps.length ? <OverlapGrid overlaps={h.overlaps.slice(0, 6)} /> : <p className="text-sm text-muted">Your funds hold different companies.</p>}
            </Card>
          </div>
          <div className="grid gap-6 lg:grid-cols-2">
            <Card>
              <CardHeader title="Biggest stocks across your equity funds" subtitle="Look-through on disclosed top holdings" icon={Layers} />
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted">
                  <tr>
                    <th className="pb-2 font-medium">Company</th>
                    <th className="pb-2 pl-3 text-right font-medium">Funds</th>
                    <th className="pb-2 pl-3 text-right font-medium">Value</th>
                    <th className="pb-2 pl-3 text-right font-medium">Share</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {h.top_exposures.map((e) => (
                    <tr key={e.holding}>
                      <td className="py-1.5">
                        {short(e.holding)} <span className="text-xs text-muted">{e.sector}</span>
                      </td>
                      <td className="py-1.5 pl-3 text-right tabular text-muted">{e.funds}</td>
                      <td className="py-1.5 pl-3 text-right tabular">{inr(e.value)}</td>
                      <td className={cx("py-1.5 pl-3 text-right tabular", Number(e.pct) >= 8 && "font-medium text-warn")}>{Number(e.pct)}%</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {h.sectors.length > 0 && (
                <div className="mt-5">
                  <div className="mb-2 text-xs font-medium text-muted">By sector</div>
                  <AllocationBar colors={{}} slices={h.sectors.slice(0, 6).map((s) => ({ label: s.sector, value: Number(s.value), pct: Number(s.pct) }))} />
                </div>
              )}
            </Card>
            <Card>
              <CardHeader title="What each fund costs" subtitle="Expense ratio on today's value" icon={Percent} />
              <table className="w-full text-sm">
                <thead className="text-left text-xs text-muted">
                  <tr>
                    <th className="pb-2 font-medium">Fund</th>
                    <th className="pb-2 pl-3 text-right font-medium">Ratio</th>
                    <th className="pb-2 pl-3 text-right font-medium">A year</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-border">
                  {h.costs.map((c) => (
                    <tr key={c.scheme_name}>
                      <td className="py-1.5">
                        {short(c.scheme_name).replace(" (regular plan)", "")} {c.plan === "regular" && <Badge tone="warn">regular</Badge>}
                      </td>
                      <td className="py-1.5 pl-3 text-right tabular">{c.expense_ratio_pct ? `${Number(c.expense_ratio_pct)}%` : "—"}</td>
                      <td className="py-1.5 pl-3 text-right tabular">{c.cost_per_year ? inr(c.cost_per_year) : "—"}</td>
                    </tr>
                  ))}
                </tbody>
              </table>
              {h.direct_savings.map((d) => (
                <p key={d.scheme_name} className="mt-4 rounded-xl bg-warn-soft/50 p-3 text-sm">
                  <span className="font-medium">{short(d.scheme_name)}</span>: the direct plan charges {Number(d.direct_ter_pct)}% against {Number(d.regular_ter_pct)}%. That&apos;s{" "}
                  <span className="font-medium tabular">{inr(d.cost_per_year)}</span> a year now, about <span className="font-medium tabular">{inr(d.horizon_difference)}</span> over{" "}
                  {d.horizon_years} years at an assumed {Number(d.assumed_return_pct)}%. Moving across is a sale: capital gains tax and exit loads apply.
                </p>
              ))}
            </Card>
          </div>
          <ul className="-mt-2 list-disc space-y-0.5 pl-5 text-xs text-muted">
            {h.notes.map((n) => (
              <li key={n}>{sentence(n)}</li>
            ))}
          </ul>
        </>
      )}
    </div>
  );
}

/** Chat card for portfolio_health. */
export function PortfolioHealthCard({ ui }: { ui: Record<string, unknown> }) {
  const s = (ui.summary ?? {}) as Partial<Health>;
  const findings = (ui.findings ?? []) as Finding[];
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Average expense ratio" value={s.weighted_ter_pct ? `${Number(s.weighted_ter_pct)}%` : "—"} icon={Percent} secondary={{ "a year": inr(s.annual_cost ?? 0) }} />
        <StatTile title="Regular plans cost" value={`${inr(s.regular_extra_per_year ?? 0)}/yr`} tone={Number(s.regular_extra_per_year) ? "critical" : "good"} icon={ReceiptIndianRupee} />
      </div>
      <ul className="divide-y divide-border">
        {findings.map((f) => (
          <FindingRow key={f.title} f={f} />
        ))}
      </ul>
      <Link href="/portfolio/health" className="text-xs font-medium text-brand hover:underline">
        Open health check →
      </Link>
    </div>
  );
}
