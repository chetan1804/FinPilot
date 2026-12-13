"use client";

import { ArrowDownLeft, ArrowLeftRight, ArrowUpRight, ChevronLeft, ChevronRight, Search } from "lucide-react";
import { useEffect, useMemo, useState } from "react";

import { Badge, Button, Card, EmptyState, PageHeader, Skeleton, cx, inputClass } from "@/components/ui";
import { ApiError, api, inr } from "@/lib/api";

type Txn = {
  id: string;
  account_id: string;
  posted_at: string;
  amount: string;
  description_raw: string;
  merchant_norm: string | null;
  category_id: string | null;
  category_name: string | null;
  category_source: "rule" | "knn" | "llm" | "user" | "none";
  category_confidence: number | null;
  source: "csv" | "receipt" | "manual";
};
type Page = { items: Txn[]; total: number; limit: number; offset: number };
type Category = { id: string; name: string; kind: string };
type Account = { id: string; name: string };

const LIMIT = 25;

/** How the category was assigned: the hybrid categorizer (rules → kNN → LLM) or the user. */
const SOURCE: Record<Txn["category_source"], { label: string; tone: "neutral" | "brand" | "good" | "warn" }> = {
  rule: { label: "rule", tone: "neutral" },
  knn: { label: "kNN", tone: "brand" },
  llm: { label: "LLM", tone: "warn" },
  user: { label: "you", tone: "good" },
  none: { label: "uncategorized", tone: "neutral" },
};

export function Transactions() {
  const [categories, setCategories] = useState<Category[]>([]);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [search, setSearch] = useState("");
  const [query, setQuery] = useState("");
  const [category, setCategory] = useState("");
  const [direction, setDirection] = useState<"" | "debit" | "credit">("");
  const [from, setFrom] = useState("");
  const [to, setTo] = useState("");
  const [offset, setOffset] = useState(0);
  const [page, setPage] = useState<{ key: string; data: Page } | null>(null);
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Category[]>("/categories"), api<Account[]>("/accounts")])
      .then(([c, a]) => {
        setCategories(c);
        setAccounts(a);
      })
      .catch(() => undefined);
  }, []);

  // debounce the search box
  useEffect(() => {
    const t = setTimeout(() => {
      setQuery(search.trim());
      setOffset(0);
    }, 300);
    return () => clearTimeout(t);
  }, [search]);

  const key = useMemo(() => {
    const p = new URLSearchParams({ limit: String(LIMIT), offset: String(offset) });
    if (query) p.set("search", query);
    if (category) p.set("category_id", category);
    if (direction) p.set("direction", direction);
    if (from) p.set("date_from", from);
    if (to) p.set("date_to", to);
    return p.toString();
  }, [query, category, direction, from, to, offset]);

  useEffect(() => {
    let live = true;
    api<Page>(`/transactions?${key}`)
      .then((data) => live && (setPage({ key, data }), setError(null)))
      .catch((e) => live && setError(e instanceof ApiError ? e.message : String(e)));
    return () => {
      live = false;
    };
  }, [key]);

  async function recategorize(t: Txn, categoryId: string) {
    const updated = await api<Txn>(`/transactions/${t.id}`, {
      method: "PATCH",
      headers: { "content-type": "application/json" },
      body: JSON.stringify({ category_id: categoryId }),
    });
    setPage((p) => p && { ...p, data: { ...p.data, items: p.data.items.map((x) => (x.id === t.id ? updated : x)) } });
  }

  const loading = !page || page.key !== key;
  const data = page?.data;
  const accountName = (id: string) => accounts.find((a) => a.id === id)?.name ?? "";
  const filtersOn = Boolean(query || category || direction || from || to);
  const pageSum = data?.items.reduce((s, t) => s + Number(t.amount), 0) ?? 0;

  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="Transactions"
        subtitle="Every transaction from your imported statements and receipts. Categories come from rules, then kNN over embeddings, then an LLM; fix one and the app learns from it."
      />

      <Card className="flex flex-col gap-3 p-4">
        <div className="flex flex-col gap-3 md:flex-row">
          <label className="relative flex-1">
            <span className="sr-only">Search transactions</span>
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-muted" aria-hidden />
            <input
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search merchant or description…"
              className={cx(inputClass, "w-full pl-9")}
            />
          </label>
          <select
            aria-label="Category"
            value={category}
            onChange={(e) => (setCategory(e.target.value), setOffset(0))}
            className={inputClass}
          >
            <option value="">All categories</option>
            {categories.map((c) => (
              <option key={c.id} value={c.id}>
                {c.name}
              </option>
            ))}
          </select>
          <div role="group" aria-label="Direction" className="flex rounded-lg border border-border bg-background p-0.5">
            {(
              [
                ["", "All"],
                ["debit", "Spent"],
                ["credit", "Received"],
              ] as const
            ).map(([v, label]) => (
              <button
                key={v}
                aria-pressed={direction === v}
                onClick={() => (setDirection(v), setOffset(0))}
                className={cx(
                  "rounded-md px-3 py-1 text-sm",
                  direction === v ? "bg-card font-medium shadow-card" : "text-muted hover:text-foreground",
                )}
              >
                {label}
              </button>
            ))}
          </div>
        </div>
        <div className="flex flex-wrap items-center gap-2 text-sm">
          <label className="flex items-center gap-2 text-muted">
            From
            <input type="date" value={from} onChange={(e) => (setFrom(e.target.value), setOffset(0))} className={inputClass} />
          </label>
          <label className="flex items-center gap-2 text-muted">
            To
            <input type="date" value={to} onChange={(e) => (setTo(e.target.value), setOffset(0))} className={inputClass} />
          </label>
          {filtersOn && (
            <Button
              variant="ghost"
              size="sm"
              onClick={() => {
                setSearch("");
                setQuery("");
                setCategory("");
                setDirection("");
                setFrom("");
                setTo("");
                setOffset(0);
              }}
            >
              Clear filters
            </Button>
          )}
          {data && (
            <span className="ml-auto text-xs text-muted tabular">
              {data.total.toLocaleString("en-IN")} transactions · this page net {inr(pageSum)}
            </span>
          )}
        </div>
      </Card>

      {error && <p className="rounded-lg bg-critical-soft px-3 py-2 text-sm text-critical">{error}</p>}

      <Card className="overflow-hidden p-0">
        {loading ? (
          <div className="flex flex-col gap-2 p-4" role="status" aria-label="Loading transactions">
            {Array.from({ length: 8 }, (_, i) => (
              <Skeleton key={i} className="h-11" />
            ))}
          </div>
        ) : data && data.items.length ? (
          <div className="overflow-x-auto">
            <table className="w-full text-sm">
              <thead>
                <tr className="border-b border-border bg-panel/60 text-left text-xs text-muted">
                  <th className="px-4 py-2.5 font-medium">Date</th>
                  <th className="px-4 py-2.5 font-medium">Merchant</th>
                  <th className="px-4 py-2.5 font-medium">Category</th>
                  <th className="px-4 py-2.5 text-right font-medium">Amount</th>
                </tr>
              </thead>
              <tbody>
                {data.items.map((t) => {
                  const amt = Number(t.amount);
                  const src = SOURCE[t.category_source] ?? SOURCE.none;
                  return (
                    <tr key={t.id} className="border-b border-border/60 last:border-0 hover:bg-panel/50">
                      <td className="whitespace-nowrap px-4 py-2.5 text-muted tabular">{t.posted_at}</td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2.5">
                          <span
                            className={cx(
                              "grid h-8 w-8 shrink-0 place-items-center rounded-full",
                              amt < 0 ? "bg-panel text-muted" : "bg-good-soft text-good",
                            )}
                          >
                            {amt < 0 ? <ArrowUpRight className="h-4 w-4" aria-hidden /> : <ArrowDownLeft className="h-4 w-4" aria-hidden />}
                          </span>
                          <div className="min-w-0">
                            <p className="truncate font-medium">{t.merchant_norm || t.description_raw}</p>
                            <p className="max-w-xs truncate text-xs text-muted" title={t.description_raw}>
                              {accountName(t.account_id)}
                              {accountName(t.account_id) ? " · " : ""}
                              {t.source}
                            </p>
                          </div>
                        </div>
                      </td>
                      <td className="px-4 py-2.5">
                        <div className="flex items-center gap-2">
                          <select
                            aria-label={`Category for ${t.merchant_norm || t.description_raw}`}
                            value={t.category_id ?? ""}
                            onChange={(e) => e.target.value && recategorize(t, e.target.value)}
                            className="max-w-44 rounded-md border border-transparent bg-transparent px-1.5 py-1 text-sm hover:border-border focus:border-brand"
                          >
                            <option value="" disabled>
                              Uncategorized
                            </option>
                            {categories.map((c) => (
                              <option key={c.id} value={c.id}>
                                {c.name}
                              </option>
                            ))}
                          </select>
                          <Badge
                            tone={src.tone}
                            className="shrink-0"
                          >
                            {src.label}
                            {t.category_confidence !== null && t.category_source !== "user"
                              ? ` ${Math.round(t.category_confidence * 100)}%`
                              : ""}
                          </Badge>
                        </div>
                      </td>
                      <td className={cx("whitespace-nowrap px-4 py-2.5 text-right font-medium tabular", amt > 0 && "text-good")}>
                        {amt > 0 ? "+" : "−"}
                        {inr(Math.abs(amt), 2)}
                      </td>
                    </tr>
                  );
                })}
              </tbody>
            </table>
          </div>
        ) : (
          <EmptyState icon={ArrowLeftRight} title={filtersOn ? "No transactions match these filters" : "No transactions yet"}>
            {filtersOn ? "Try a wider date range or clear the filters." : "Import a bank statement CSV on the Documents page."}
          </EmptyState>
        )}
        {data && data.total > LIMIT && (
          <div className="flex items-center justify-between border-t border-border px-4 py-2.5 text-xs text-muted">
            <span className="tabular">
              {offset + 1}–{Math.min(offset + LIMIT, data.total)} of {data.total.toLocaleString("en-IN")}
            </span>
            <div className="flex gap-1">
              <Button variant="secondary" size="sm" disabled={offset === 0 || loading} onClick={() => setOffset(Math.max(0, offset - LIMIT))}>
                <ChevronLeft className="h-3.5 w-3.5" aria-hidden /> Previous
              </Button>
              <Button
                variant="secondary"
                size="sm"
                disabled={offset + LIMIT >= data.total || loading}
                onClick={() => setOffset(offset + LIMIT)}
              >
                Next <ChevronRight className="h-3.5 w-3.5" aria-hidden />
              </Button>
            </div>
          </div>
        )}
      </Card>
    </div>
  );
}
