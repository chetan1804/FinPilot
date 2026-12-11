"use client";

import { useCallback, useEffect, useState } from "react";

import { FileText, LoaderCircle, Receipt, ShieldAlert, Trash2, Upload } from "lucide-react";

import { Alert, Badge, Button, Card, EmptyState, PageHeader, inputClass } from "@/components/ui";
import { ApiError, api, inr, postJson } from "@/lib/api";

type Doc = {
  id: string;
  title: string;
  doc_type: string;
  status: string;
  created_at: string;
  flagged_injection: boolean;
};
type Draft = {
  merchant: string | null;
  posted_at: string | null;
  amount: string | null;
  tax: string | null;
  category: string | null;
  items: { description: string; amount: string | null }[];
  confidence: { merchant: number; date: number; total: number };
  needs_review: string[];
};
type Account = { id: string; name: string };
type Category = { id: string; name: string; kind: string };

const RECEIPT_TYPES = ["image/png", "image/jpeg", "image/webp"];

export function Documents() {
  const [docs, setDocs] = useState<Doc[]>([]);
  const [busy, setBusy] = useState<string | null>(null);
  const [message, setMessage] = useState<{ tone: "ok" | "error"; text: string } | null>(null);
  const [draft, setDraft] = useState<Draft | null>(null);

  const load = useCallback(async () => setDocs(await api<Doc[]>("/documents")), []);
  useEffect(() => {
    api<Doc[]>("/documents")
      .then(setDocs)
      .catch((e) => setMessage({ tone: "error", text: String(e.message ?? e) }));
  }, [load]);

  async function upload(file: File) {
    const receipt = RECEIPT_TYPES.includes(file.type);
    const body = new FormData();
    body.append("file", file);
    setBusy(receipt ? "Reading the receipt (this takes a moment on a local model)…" : "Uploading…");
    setMessage(null);
    try {
      if (receipt) {
        const out = await api<{ draft: Draft }>("/documents/receipts", { method: "POST", body });
        setDraft(out.draft);
      } else {
        const out = await api<{ created: boolean; chunks: number; flagged_injection: boolean }>(
          "/documents",
          { method: "POST", body },
        );
        setMessage({
          tone: out.flagged_injection ? "error" : "ok",
          text: out.flagged_injection
            ? "Uploaded, but it contains instructions aimed at an AI, so it is excluded from answers."
            : out.created
              ? `Added ${file.name} (${out.chunks} passages).`
              : `${file.name} was already uploaded.`,
        });
      }
      await load();
    } catch (e) {
      setMessage({ tone: "error", text: e instanceof ApiError ? e.message : "Upload failed" });
    } finally {
      setBusy(null);
    }
  }

  return (
    <div className="rise flex flex-col gap-6">
      <PageHeader
        title="Documents"
        subtitle="Upload statements and notes to ground answers in your own files, or snap a receipt to add a transaction."
      />
      <label
        className="flex cursor-pointer flex-col items-center gap-2 rounded-2xl border-2 border-dashed border-border bg-card p-10 text-center text-sm transition-colors hover:border-brand hover:bg-brand-soft/40"
        onDragOver={(e) => e.preventDefault()}
        onDrop={(e) => {
          e.preventDefault();
          const f = e.dataTransfer.files[0];
          if (f) upload(f);
        }}
      >
        <span className="rounded-full bg-brand-soft p-3 text-brand">
          <Upload className="h-5 w-5" aria-hidden />
        </span>
        <span className="font-medium">Drop a file or click to upload</span>
        <span className="text-muted">
          Statements (PDF, CSV), notes (Markdown, text) — or a receipt photo (PNG, JPEG, WebP) to turn
          into a transaction
        </span>
        <input
          type="file"
          className="sr-only"
          accept=".pdf,.csv,.md,.txt,image/png,image/jpeg,image/webp"
          onChange={(e) => {
            const f = e.target.files?.[0];
            if (f) upload(f);
            e.target.value = "";
          }}
        />
      </label>
      {busy && (
        <p className="flex items-center gap-2 text-sm text-muted" role="status">
          <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
          {busy}
        </p>
      )}
      {message && <Alert tone={message.tone === "ok" ? "good" : "critical"}>{message.text}</Alert>}
      {draft && (
        <ReceiptReview
          draft={draft}
          onDone={(text) => {
            setDraft(null);
            if (text) setMessage({ tone: "ok", text });
          }}
        />
      )}
      <Card className="p-0">
        <div className="border-b border-border px-5 py-3 text-sm font-semibold">Your files</div>
        {docs.length ? (
          <ul className="divide-y divide-border">
            {docs.map((d) => (
              <li key={d.id} className="flex items-center gap-3 px-5 py-3 text-sm">
                <span className="rounded-lg bg-panel p-2 text-muted">
                  {d.doc_type === "receipt" ? <Receipt className="h-4 w-4" aria-hidden /> : <FileText className="h-4 w-4" aria-hidden />}
                </span>
                <div className="min-w-0 flex-1">
                  <p className="truncate font-medium">{d.title}</p>
                  <p className="text-xs text-muted">
                    {d.doc_type} · added {d.created_at.slice(0, 10)}
                  </p>
                </div>
                {d.flagged_injection && (
                  <Badge tone="critical">
                    <ShieldAlert className="h-3 w-3" aria-hidden />
                    excluded: suspicious content
                  </Badge>
                )}
                <button
                  aria-label={`Delete ${d.title}`}
                  className="rounded-md p-1.5 text-muted hover:bg-critical-soft hover:text-critical"
                  onClick={async () => {
                    await api(`/documents/${d.id}`, { method: "DELETE" });
                    await load();
                  }}
                >
                  <Trash2 className="h-4 w-4" aria-hidden />
                </button>
              </li>
            ))}
          </ul>
        ) : (
          <EmptyState icon={FileText} title="No documents yet">
            Upload a bank statement or a note to start.
          </EmptyState>
        )}
      </Card>
    </div>
  );
}

function ReceiptReview({ draft, onDone }: { draft: Draft; onDone: (msg?: string) => void }) {
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [categories, setCategories] = useState<Category[]>([]);
  const [form, setForm] = useState({
    merchant: draft.merchant ?? "",
    posted_at: draft.posted_at ?? "",
    amount: draft.amount ?? "",
    category: draft.category ?? "",
    account_id: "",
  });
  const [error, setError] = useState<string | null>(null);

  useEffect(() => {
    Promise.all([api<Account[]>("/accounts"), api<Category[]>("/categories")]).then(([a, c]) => {
      setAccounts(a);
      setCategories(c.filter((x) => x.kind === "expense"));
      setForm((f) => ({ ...f, account_id: f.account_id || a[0]?.id || "" }));
    });
  }, []);

  const review = new Set(draft.needs_review);
  const field = (name: "merchant" | "posted_at" | "amount", label: string, conf: number, type = "text") => {
    const key = name === "posted_at" ? "date" : name === "amount" ? "total" : "merchant";
    const flagged = review.has(key);
    return (
      <label className="flex flex-col gap-1 text-sm">
        <span>
          {label}{" "}
          <span className={`text-xs ${flagged ? "text-critical" : "text-muted"}`}>
            {flagged ? "⚠ please check" : `${Math.round(conf * 100)}% sure`}
          </span>
        </span>
        <input
          type={type}
          value={form[name]}
          onChange={(e) => setForm({ ...form, [name]: e.target.value })}
          className={`${inputClass} ${flagged ? "border-critical" : ""}`}
        />
      </label>
    );
  };

  async function save() {
    setError(null);
    const category = categories.find((c) => c.name === form.category);
    try {
      await postJson("/transactions", {
        account_id: form.account_id,
        posted_at: form.posted_at,
        amount: `-${Math.abs(Number(form.amount)).toFixed(2)}`,
        description: form.merchant,
        category_id: category?.id ?? null,
        notes: "Added from receipt",
      });
      onDone(`Added ${inr(form.amount, 2)} at ${form.merchant}.`);
    } catch (e) {
      setError(e instanceof ApiError ? e.message : "Could not save");
    }
  }

  return (
    <section
      className="rise rounded-2xl border border-brand/40 bg-card p-5 shadow-card"
      aria-label="Review receipt"
      data-testid="receipt-review"
    >
      <h2 className="flex items-center gap-2 text-sm font-semibold">
        <Receipt className="h-4 w-4 text-brand" aria-hidden />
        Review the receipt before adding it
      </h2>
      <div className="mt-3 grid gap-3 sm:grid-cols-3">
        {field("merchant", "Merchant", draft.confidence.merchant)}
        {field("posted_at", "Date", draft.confidence.date, "date")}
        {field("amount", "Total (₹)", draft.confidence.total, "number")}
        <label className="flex flex-col gap-1 text-sm">
          Category
          <select
            value={form.category}
            onChange={(e) => setForm({ ...form, category: e.target.value })}
            className={inputClass}
          >
            <option value="">Uncategorized</option>
            {categories.map((c) => (
              <option key={c.id}>{c.name}</option>
            ))}
          </select>
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Account
          <select
            value={form.account_id}
            onChange={(e) => setForm({ ...form, account_id: e.target.value })}
            className={inputClass}
          >
            {accounts.map((a) => (
              <option key={a.id} value={a.id}>
                {a.name}
              </option>
            ))}
          </select>
        </label>
      </div>
      {!!draft.items.length && (
        <ul className="mt-3 text-xs text-muted">
          {draft.items.map((it, i) => (
            <li key={i}>
              {it.description} — {inr(it.amount, 2)}
            </li>
          ))}
        </ul>
      )}
      {error && <p className="mt-2 text-sm text-critical">{error}</p>}
      <div className="mt-3 flex gap-2">
        <Button onClick={save} disabled={!form.account_id || !form.amount || !form.posted_at || !form.merchant}>
          Add transaction
        </Button>
        <Button variant="secondary" onClick={() => onDone()}>
          Discard
        </Button>
      </div>
    </section>
  );
}
