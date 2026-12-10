"use client";

import { useCallback, useEffect, useState } from "react";

import { ApiError, api, postJson } from "@/lib/api";

type Memory = { id: string; kind: string; content: string; created_at: string };
const KINDS = ["fact", "preference", "goal", "merchant", "correction"];

export function Memories() {
  const [items, setItems] = useState<Memory[] | null>(null);
  const [content, setContent] = useState("");
  const [kind, setKind] = useState("fact");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => setItems(await api<Memory[]>("/memories")), []);
  useEffect(() => {
    api<Memory[]>("/memories")
      .then(setItems)
      .catch((e) => setError(String(e.message ?? e)));
  }, [load]);

  async function add(e: React.FormEvent) {
    e.preventDefault();
    setError(null);
    try {
      await postJson("/memories", { kind, content });
      setContent("");
      await load();
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Could not save");
    }
  }

  return (
    <div className="flex max-w-3xl flex-col gap-6">
      <div>
        <h1 className="text-xl font-semibold tracking-tight">What FinPilot remembers</h1>
        <p className="text-sm text-muted">
          Learned from your conversations (preferences, goals, what merchants mean to you). Delete
          anything you don&apos;t want kept — it is wiped immediately.
        </p>
      </div>
      <form onSubmit={add} className="flex gap-2">
        <select
          aria-label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className="rounded-md border border-border bg-background px-2 text-sm"
        >
          {KINDS.map((k) => (
            <option key={k}>{k}</option>
          ))}
        </select>
        <input
          aria-label="New memory"
          value={content}
          onChange={(e) => setContent(e.target.value)}
          placeholder="e.g. My salary arrives on the 1st"
          minLength={3}
          maxLength={300}
          className="flex-1 rounded-md border border-border bg-background px-3 py-2 text-sm"
        />
        <button disabled={content.trim().length < 3} className="rounded-md bg-accent px-3 text-sm font-medium text-white disabled:opacity-50">
          Remember
        </button>
      </form>
      {error && <p role="alert" className="text-sm text-critical">{error}</p>}
      {items === null ? (
        <p className="text-sm text-muted" role="status">Loading…</p>
      ) : items.length ? (
        <ul className="flex flex-col divide-y divide-border rounded-xl border border-border" data-testid="memories">
          {items.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-4 py-2.5 text-sm">
              <span className="w-24 shrink-0 text-xs uppercase tracking-wide text-muted">{m.kind}</span>
              <span className="flex-1">{m.content}</span>
              <button
                aria-label={`Forget: ${m.content}`}
                className="text-xs text-muted hover:text-critical"
                onClick={async () => {
                  await api(`/memories/${m.id}`, { method: "DELETE" });
                  await load();
                }}
              >
                Forget
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <p className="text-sm text-muted">Nothing remembered yet.</p>
      )}
      {!!items?.length && (
        <button
          className="self-start text-xs text-muted underline hover:text-critical"
          onClick={async () => {
            if (window.confirm("Forget everything FinPilot remembers about you?")) {
              await api("/memories", { method: "DELETE" });
              await load();
            }
          }}
        >
          Forget everything
        </button>
      )}
    </div>
  );
}
