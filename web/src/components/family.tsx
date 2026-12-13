"use client";

import { Banknote, HandCoins, Landmark, Share2, Users, X } from "lucide-react";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";

import { DataTable, StatTile } from "@/components/charts";
import { big } from "@/components/retirement";
import { Alert, Badge, Button, Card, CardHeader, PageHeader, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";
import { BRAND } from "@/lib/brand";

/** Family view (ADR-0026): your summary and those family members share with you. Totals only. */

type Member = {
  name: string;
  is_me: boolean;
  share_id: string | null;
  net_worth: string;
  assets: string;
  liabilities: string;
  funds_value: string;
  funds_invested: string;
  funds_gain: string;
  xirr_pct: string | null;
  monthly_emis: string;
  emergency_months: string | null;
  emergency_status: string;
};
type Share = { id: string; name: string; email: string; since: string };
export type Family = {
  as_of: string;
  members: Member[];
  combined: { net_worth: string; assets: string; liabilities: string; funds_value: string; monthly_emis: string };
  shared_with_me: Share[];
  i_share_with: Share[];
  notes: string[];
};

const since = (d: string) => new Date(`${d}T00:00:00`).toLocaleDateString("en-IN", { day: "numeric", month: "short", year: "numeric" });

function ShareList({ title, shares, verb, onRemove }: { title: string; shares: Share[]; verb: string; onRemove: (s: Share) => void }) {
  return (
    <div>
      <h3 className="mb-1 text-xs font-medium uppercase tracking-wide text-muted">{title}</h3>
      {shares.length === 0 ? (
        <p className="text-sm text-muted">No one.</p>
      ) : (
        <ul className="flex flex-col divide-y divide-border text-sm" aria-label={title}>
          {shares.map((s) => (
            <li key={s.id} className="flex items-center justify-between gap-3 py-1.5">
              <span className="min-w-0 truncate">
                {s.name} <span className="text-xs text-muted">· {s.email} · since {since(s.since)}</span>
              </span>
              <Button size="sm" variant="ghost" aria-label={`${verb} ${s.name}`} onClick={() => onRemove(s)}>
                <X className="h-3.5 w-3.5" aria-hidden /> {verb}
              </Button>
            </li>
          ))}
        </ul>
      )}
    </div>
  );
}

export function FamilyView() {
  const [f, setF] = useState<Family | null>(null);
  const [error, setError] = useState<string | null>(null);
  const [email, setEmail] = useState("");
  const [shareError, setShareError] = useState<string | null>(null);
  const load = useCallback(async () => {
    try {
      setF(await api<Family>("/family"));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not load the family view");
    }
  }, []);
  useEffect(() => {
    // eslint-disable-next-line react-hooks/set-state-in-effect -- fetch on mount
    void load();
  }, [load]);
  const share = async (e: React.FormEvent) => {
    e.preventDefault();
    setShareError(null);
    try {
      setF(await postJson<Family>("/family/shares", { email: email.trim() }));
      setEmail("");
    } catch (err) {
      setShareError(err instanceof ApiError ? err.message : "Could not share");
    }
  };
  const remove = (question: string) => async (s: Share) => {
    if (!window.confirm(question.replace("{name}", s.name))) return;
    setF(await api<Family>(`/family/shares/${s.id}`, { method: "DELETE" }));
  };
  const c = f?.combined;
  return (
    <div className="flex flex-col gap-6">
      <PageHeader
        title="Family"
        subtitle="Your money and that of family members who share theirs with you, added up. They see totals only, never transactions, holdings or chats. Ask in chat: “what is our family's net worth?”"
      />
      {error && <Alert tone="critical">{error}</Alert>}
      {!f && !error && <Skeleton className="h-40" />}
      {f && c && (
        <>
          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
            <StatTile title="Family net worth" value={big(c.net_worth)} icon={Landmark} secondary={{ people: String(f.members.length) }} />
            <StatTile title="Assets" value={big(c.assets)} icon={Banknote} />
            <StatTile title="Loans" value={big(c.liabilities)} icon={HandCoins} secondary={Number(c.monthly_emis) > 0 ? { "EMIs a month": inr(c.monthly_emis) } : undefined} />
            <StatTile title="Mutual funds" value={big(c.funds_value)} icon={Users} />
          </div>
          <Card>
            <CardHeader title="Members" subtitle={`As of ${since(f.as_of)}`} icon={Users} />
            <DataTable
              columns={["who", "net worth", "assets", "loans", "funds", "XIRR", "emergency months"]}
              rows={f.members.map((m) => [m.is_me ? `${m.name} (you)` : m.name, inr(m.net_worth), inr(m.assets), inr(m.liabilities), inr(m.funds_value), m.xirr_pct ? `${m.xirr_pct}%` : "—", m.emergency_months ?? "—"])}
            />
          </Card>
          <Card>
            <CardHeader title="Sharing" subtitle={`Share a read-only summary of your money with another ${BRAND.name} user. Either of you can stop it at any time.`} icon={Share2} />
            <form onSubmit={share} aria-label="Share my summary" className="mb-4 flex flex-col gap-2 sm:flex-row">
              <input aria-label="Their email" type="email" required className={cx(inputClass, "min-w-0 flex-1")} placeholder={`family member's ${BRAND.name} email`} value={email} onChange={(e) => setEmail(e.target.value)} />
              <Button type="submit" size="sm" className="shrink-0">
                <Share2 className="h-3.5 w-3.5" aria-hidden /> Share my summary
              </Button>
            </form>
            {shareError && <p className="mb-3 text-xs text-critical">{shareError}</p>}
            <div className="grid gap-4 md:grid-cols-2">
              <ShareList title="You share with" shares={f.i_share_with} verb="Stop sharing with" onRemove={remove("Stop sharing your summary with {name}?")} />
              <ShareList title="Shared with you" shares={f.shared_with_me} verb="Remove" onRemove={remove("Stop seeing {name}'s summary?")} />
            </div>
          </Card>
          {f.notes.length > 0 && (
            <ul className="flex flex-col gap-1 text-xs text-muted">
              {f.notes.map((n) => (
                <li key={n}>{n}</li>
              ))}
            </ul>
          )}
        </>
      )}
    </div>
  );
}

export function FamilyCard({ ui }: { ui: Record<string, unknown> }) {
  const c = (ui.combined ?? {}) as Partial<Family["combined"]>;
  const members = (ui.members ?? []) as Member[];
  return (
    <div className="flex flex-col gap-3">
      <div className="grid gap-4 sm:grid-cols-2">
        <StatTile title="Family net worth" value={big(c.net_worth)} icon={Landmark} secondary={{ people: String(members.length) }} />
        <StatTile title="Mutual funds" value={big(c.funds_value)} icon={Users} />
      </div>
      <ul className="flex flex-wrap gap-2 text-xs">
        {members.map((m) => (
          <li key={m.name}>
            <Badge tone={m.is_me ? "brand" : undefined}>
              {m.name}: {big(m.net_worth)}
            </Badge>
          </li>
        ))}
      </ul>
      <Link href="/family" className="text-xs font-medium text-brand hover:underline">
        Open family view →
      </Link>
    </div>
  );
}
