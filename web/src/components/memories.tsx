"use client";

import { useCallback, useEffect, useState } from "react";

import { Brain, Trash2 } from "lucide-react";

import { Alert, Badge, Button, Card, EmptyState, PageHeader, Skeleton, inputClass } from "@/components/ui";
import { ApiError, api, postJson } from "@/lib/api";
import { BRAND } from "@/lib/brand";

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
    <div className="rise flex max-w-3xl flex-col gap-6">
      <PageHeader
        title={`What ${BRAND.name} remembers`}
        subtitle="Learned from your conversations: preferences, goals, what merchants mean to you. Delete anything you don't want kept; it is wiped immediately."
      />
      <form onSubmit={add} className="flex flex-col gap-2 sm:flex-row">
        <select
          aria-label="Kind"
          value={kind}
          onChange={(e) => setKind(e.target.value)}
          className={inputClass}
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
          className={`${inputClass} flex-1`}
        />
        <Button disabled={content.trim().length < 3}>Remember</Button>
      </form>
      {error && <Alert tone="critical">{error}</Alert>}
      {items === null ? (
        <div className="flex flex-col gap-2" role="status" aria-label="Loading">
          <Skeleton className="h-12" />
          <Skeleton className="h-12" />
          <Skeleton className="h-12" />
        </div>
      ) : items.length ? (
        <ul className="flex flex-col divide-y divide-border rounded-2xl border border-border bg-card shadow-card" data-testid="memories">
          {items.map((m) => (
            <li key={m.id} className="flex items-center gap-3 px-4 py-3 text-sm">
              <Badge tone={m.kind === "goal" ? "good" : m.kind === "correction" ? "warn" : "brand"} className="w-24 shrink-0 justify-center capitalize">
                {m.kind}
              </Badge>
              <span className="flex-1">{m.content}</span>
              <button
                aria-label={`Forget: ${m.content}`}
                className="inline-flex items-center gap-1 rounded-md px-2 py-1 text-xs text-muted hover:bg-critical-soft hover:text-critical"
                onClick={async () => {
                  await api(`/memories/${m.id}`, { method: "DELETE" });
                  await load();
                }}
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden />
                Forget
              </button>
            </li>
          ))}
        </ul>
      ) : (
        <Card>
          <EmptyState icon={Brain} title="Nothing remembered yet">
            {BRAND.name} saves preferences and goals from your chats, or add one above.
          </EmptyState>
        </Card>
      )}
      {!!items?.length && (
        <button
          className="self-start text-xs text-muted underline hover:text-critical"
          onClick={async () => {
            if (window.confirm(`Forget everything ${BRAND.name} remembers about you?`)) {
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
