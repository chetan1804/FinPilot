"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import { UiBlock } from "@/components/charts";
import { ApiError, api, postJson, streamEvents, type SseEvent } from "@/lib/api";

type Thread = { id: string; title: string; last_active_at: string };
type Step =
  | { kind: "node"; node: string }
  | { kind: "plan"; index: number; of: number; agent: string; instruction: string }
  | {
      kind: "tool";
      id: string;
      tool: string;
      agent?: string;
      args?: unknown;
      ok?: boolean;
      latency_ms?: number;
      error?: { message?: string };
    };
type Proposal = {
  proposal_id: string;
  tool: string;
  summary: string;
  args?: Record<string, unknown>;
  status: "pending" | "approved" | "rejected" | "expired";
};
type Done = {
  route?: string;
  outcome?: string;
  grounded?: boolean;
  cached?: boolean;
  latency_ms?: number;
  usage?: { llm_calls?: number; tokens?: number; cost_usd?: string };
};
type Msg = {
  id: string;
  role: "user" | "assistant";
  content: string;
  ui: Record<string, unknown>[];
  citations: { id: string; label: string }[];
  steps: Step[];
  proposal?: Proposal;
  done?: Done;
  error?: string;
  streaming?: boolean;
};

const NODE_LABELS: Record<string, string> = {
  input_guard: "Checking the request",
  load_context: "Loading context",
  supervisor: "Routing",
  planner: "Planning",
  execute_step: "Working",
  synthesize: "Combining results",
  critic: "Checking the answer",
  rewrite: "Revising",
  output_guard: "Final safety check",
  finalize: "Answering",
};

const newMsg = (role: Msg["role"], content = ""): Msg => ({
  id: crypto.randomUUID(),
  role,
  content,
  ui: [],
  citations: [],
  steps: [],
});

function setThreadInUrl(id: string | null) {
  const url = new URL(window.location.href);
  if (id) url.searchParams.set("t", id);
  else url.searchParams.delete("t");
  window.history.replaceState(null, "", url);
}

export function Chat() {
  const [threads, setThreads] = useState<Thread[]>([]);
  const [threadId, setThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<Msg[]>([]);
  const [input, setInput] = useState("");
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [showSteps, setShowSteps] = useState(true);
  const abortRef = useRef<AbortController | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadThreads = useCallback(async () => {
    setThreads(await api<Thread[]>("/threads"));
  }, []);

  const openThread = useCallback(async (id: string) => {
    setThreadId(id);
    setThreadInUrl(id);
    setError(null);
    const detail = await api<{
      messages: { role: "user" | "assistant"; content: string }[];
      pending_action: (Omit<Proposal, "status"> & { ui?: unknown }) | null;
    }>(`/threads/${id}`);
    const msgs = detail.messages.map((m) => newMsg(m.role, m.content));
    if (detail.pending_action) {
      const last = msgs.findLast((m) => m.role === "assistant") ?? newMsg("assistant");
      if (!msgs.includes(last)) msgs.push(last);
      last.proposal = { ...detail.pending_action, status: "pending" };
    }
    setMessages(msgs);
  }, []);

  useEffect(() => {
    api<Thread[]>("/threads")
      .then(setThreads)
      .catch((e) => setError(String(e.message ?? e)));
    const t = new URLSearchParams(window.location.search).get("t");
    if (t) {
      // restore the thread from the URL once mounted (window is not available during SSR)
      Promise.resolve(t)
        .then(openThread)
        .catch(() => setThreadInUrl(null));
    }
  }, [openThread]);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth", block: "end" });
  }, [messages]);

  const patchLast = (fn: (m: Msg) => Msg) =>
    setMessages((prev) => {
      const i = prev.findLastIndex((m) => m.role === "assistant");
      if (i < 0) return prev;
      const next = [...prev];
      next[i] = fn(next[i]);
      return next;
    });

  function apply(ev: SseEvent) {
    const d = ev.data as Record<string, unknown>;
    switch (ev.event) {
      case "node_start":
        patchLast((m) => ({ ...m, steps: [...m.steps, { kind: "node", node: String(d.node) }] }));
        break;
      case "step":
        patchLast((m) => ({
          ...m,
          steps: [...m.steps, { kind: "plan", ...(d as Omit<Extract<Step, { kind: "plan" }>, "kind">) }],
        }));
        break;
      case "tool_call":
        patchLast((m) => ({
          ...m,
          steps: [...m.steps, { kind: "tool", id: String(d.id), tool: String(d.tool), agent: d.agent as string, args: d.args }],
        }));
        break;
      case "tool_result":
        patchLast((m) => ({
          ...m,
          ui: d.ui ? [...m.ui, d.ui as Record<string, unknown>] : m.ui,
          steps: m.steps.map((s) =>
            s.kind === "tool" && s.id === d.id
              ? { ...s, ok: Boolean(d.ok), latency_ms: d.latency_ms as number, error: d.error as { message?: string } }
              : s,
          ),
        }));
        break;
      case "token":
        patchLast((m) => ({ ...m, content: m.content + String(d.text ?? "") }));
        break;
      case "citation":
        patchLast((m) => ({ ...m, citations: [...m.citations, { id: String(d.id), label: String(d.label) }] }));
        break;
      case "interrupt":
        patchLast((m) => ({
          ...m,
          proposal: {
            proposal_id: String(d.proposal_id),
            tool: String(d.tool),
            summary: String(d.summary),
            args: d.args as Record<string, unknown>,
            status: "pending",
          },
        }));
        break;
      case "proposal_expired":
        patchLast((m) => (m.proposal ? { ...m, proposal: { ...m.proposal, status: "expired" } } : m));
        break;
      case "error":
        patchLast((m) => ({ ...m, error: String(d.message ?? "Something went wrong") }));
        break;
      case "done":
        patchLast((m) => ({ ...m, done: d as Done, streaming: false }));
        break;
    }
  }

  async function run(path: string, body: unknown) {
    const controller = new AbortController();
    abortRef.current = controller;
    setBusy(true);
    try {
      for await (const ev of streamEvents(path, body, controller.signal)) apply(ev);
    } catch (e) {
      if ((e as Error).name !== "AbortError") {
        const msg = e instanceof ApiError ? e.message : "Connection lost";
        patchLast((m) => ({ ...m, error: msg }));
      }
    } finally {
      patchLast((m) => ({ ...m, streaming: false }));
      setBusy(false);
      abortRef.current = null;
      loadThreads().catch(() => undefined);
    }
  }

  async function send(e?: React.FormEvent) {
    e?.preventDefault();
    const text = input.trim();
    if (!text || busy) return;
    setInput("");
    setError(null);
    let id = threadId;
    if (!id) {
      const t = await postJson<Thread>("/threads", { title: text.slice(0, 60) });
      id = t.id;
      setThreadId(id);
      setThreadInUrl(id);
    }
    // a new message supersedes any pending confirmation
    setMessages((prev) => [
      ...prev.map((m) =>
        m.proposal?.status === "pending" ? { ...m, proposal: { ...m.proposal, status: "expired" as const } } : m,
      ),
      newMsg("user", text),
      { ...newMsg("assistant"), streaming: true },
    ]);
    await run(`/chat/${id}/stream`, { message: text });
  }

  async function decide(proposal: Proposal, decision: "approve" | "reject") {
    if (!threadId) return;
    setMessages((prev) => [
      ...prev.map((m) =>
        m.proposal?.proposal_id === proposal.proposal_id
          ? { ...m, proposal: { ...proposal, status: decision === "approve" ? ("approved" as const) : ("rejected" as const) } }
          : m,
      ),
      { ...newMsg("assistant"), streaming: true },
    ]);
    await run(`/threads/${threadId}/resume`, { proposal_id: proposal.proposal_id, decision });
  }

  async function removeThread(id: string) {
    await api(`/threads/${id}`, { method: "DELETE" });
    if (id === threadId) {
      setThreadId(null);
      setMessages([]);
      setThreadInUrl(null);
    }
    await loadThreads();
  }

  return (
    <div className="grid flex-1 gap-4 md:grid-cols-[220px_1fr]">
      <aside className="flex flex-col gap-2" aria-label="Conversations">
        <button
          className="rounded-md border border-border px-3 py-2 text-left text-sm hover:bg-panel"
          onClick={() => {
            setThreadId(null);
            setMessages([]);
            setThreadInUrl(null);
          }}
        >
          + New chat
        </button>
        <ul className="flex flex-col gap-0.5">
          {threads.map((t) => (
            <li key={t.id} className="group flex items-center">
              <button
                onClick={() => openThread(t.id)}
                className={`flex-1 truncate rounded-md px-3 py-1.5 text-left text-sm ${t.id === threadId ? "bg-panel font-medium" : "text-muted hover:text-foreground"}`}
              >
                {t.title}
              </button>
              <button
                aria-label={`Delete ${t.title}`}
                onClick={() => removeThread(t.id)}
                className="px-1 text-xs text-muted opacity-0 group-hover:opacity-100"
              >
                ✕
              </button>
            </li>
          ))}
        </ul>
      </aside>

      <section className="flex min-h-[70vh] flex-col">
        <div className="mb-2 flex items-center justify-end">
          <label className="flex items-center gap-2 text-xs text-muted">
            <input type="checkbox" checked={showSteps} onChange={(e) => setShowSteps(e.target.checked)} />
            Show steps
          </label>
        </div>
        <div className="flex flex-1 flex-col gap-4 overflow-y-auto" aria-live="polite">
          {!messages.length && (
            <div className="m-auto max-w-md text-center text-sm text-muted">
              <p className="mb-3">Ask about your spending, budgets, subscriptions or goals.</p>
              {["How much did I spend last month?", "Which subscriptions am I paying for?", "Set a dining budget of 6000"].map(
                (s) => (
                  <button key={s} onClick={() => setInput(s)} className="m-1 rounded-full border border-border px-3 py-1 hover:bg-panel">
                    {s}
                  </button>
                ),
              )}
            </div>
          )}
          {messages.map((m) => (
            <Message key={m.id} m={m} showSteps={showSteps} busy={busy} onDecide={decide} />
          ))}
          <div ref={bottomRef} />
        </div>
        {error && <p className="text-sm text-critical">{error}</p>}
        <form onSubmit={send} className="mt-3 flex gap-2">
          <textarea
            aria-label="Message"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            onKeyDown={(e) => {
              if (e.key === "Enter" && !e.shiftKey) {
                e.preventDefault();
                send();
              }
            }}
            rows={2}
            maxLength={4000}
            placeholder="Ask FinPilot…"
            className="flex-1 resize-none rounded-md border border-border bg-background px-3 py-2 text-sm"
          />
          {busy ? (
            <button type="button" onClick={() => abortRef.current?.abort()} className="rounded-md border border-border px-4 text-sm">
              Stop
            </button>
          ) : (
            <button type="submit" disabled={!input.trim()} className="rounded-md bg-accent px-4 text-sm font-medium text-white disabled:opacity-50">
              Send
            </button>
          )}
        </form>
      </section>
    </div>
  );
}

function Message({
  m,
  showSteps,
  busy,
  onDecide,
}: {
  m: Msg;
  showSteps: boolean;
  busy: boolean;
  onDecide: (p: Proposal, d: "approve" | "reject") => void;
}) {
  if (m.role === "user") {
    return (
      <div className="ml-auto max-w-[80%] whitespace-pre-wrap rounded-2xl bg-panel px-4 py-2 text-sm" data-testid="user-message">
        {m.content}
      </div>
    );
  }
  const current = [...m.steps].reverse().find((s) => s.kind === "node") as { node: string } | undefined;
  return (
    <div className="flex max-w-[90%] flex-col gap-2" data-testid="assistant-message">
      {showSteps && m.steps.some((s) => s.kind !== "node") && <StepsPanel steps={m.steps} />}
      {m.streaming && !m.content && (
        <p className="text-sm text-muted" role="status">
          {NODE_LABELS[current?.node ?? ""] ?? "Thinking"}…
        </p>
      )}
      {m.ui.map((ui, i) => (
        <div key={i} className="rounded-xl border border-border p-3">
          <UiBlock ui={ui} />
        </div>
      ))}
      {m.content && <div className="whitespace-pre-wrap text-sm leading-relaxed">{m.content}</div>}
      {m.error && <p className="text-sm text-critical">{m.error}</p>}
      {m.proposal && <ProposalCard p={m.proposal} busy={busy} onDecide={onDecide} />}
      {!!m.citations.length && (
        <div className="flex flex-wrap gap-1" aria-label="Sources">
          {m.citations.map((c) => (
            <span key={c.id} title={c.id} className="rounded-full border border-border px-2 py-0.5 text-[11px] text-muted">
              {c.label}
            </span>
          ))}
        </div>
      )}
      {m.done && (
        <p className="text-[11px] text-muted" data-testid="turn-meta">
          {m.done.route && m.done.route !== "none" ? `${m.done.route} · ` : ""}
          {m.done.cached ? "cached · " : ""}
          {m.done.outcome === "ok" && m.done.grounded ? "numbers verified · " : ""}
          {m.done.outcome === "blocked" ? "declined by policy · " : ""}
          {m.done.latency_ms ? `${(m.done.latency_ms / 1000).toFixed(1)}s` : ""}
        </p>
      )}
    </div>
  );
}

function StepsPanel({ steps }: { steps: Step[] }) {
  const items = steps.filter((s) => s.kind !== "node");
  return (
    <details className="rounded-lg border border-border bg-panel px-3 py-2 text-xs" open>
      <summary className="cursor-pointer text-muted">Steps ({items.length})</summary>
      <ol className="mt-1 flex flex-col gap-1" data-testid="steps">
        {items.map((s, i) =>
          s.kind === "plan" ? (
            <li key={i} className="text-muted">
              Step {s.index + 1}/{s.of} · <span className="text-foreground">{s.agent}</span>: {s.instruction}
            </li>
          ) : s.kind === "tool" ? (
            <li key={i} className="flex flex-wrap items-center gap-1">
              <span aria-hidden>{s.ok === undefined ? "◌" : s.ok ? "✓" : "✕"}</span>
              <code className="font-mono">{s.tool}</code>
              {s.args !== undefined && (
                <code className="truncate font-mono text-muted" title={JSON.stringify(s.args)}>
                  {JSON.stringify(s.args).slice(0, 80)}
                </code>
              )}
              {s.latency_ms !== undefined && <span className="text-muted">{Math.round(s.latency_ms)} ms</span>}
              {s.error?.message && <span className="text-critical">{s.error.message}</span>}
            </li>
          ) : null,
        )}
      </ol>
    </details>
  );
}

function ProposalCard({
  p,
  busy,
  onDecide,
}: {
  p: Proposal;
  busy: boolean;
  onDecide: (p: Proposal, d: "approve" | "reject") => void;
}) {
  const label = { pending: null, approved: "Approved", rejected: "Rejected", expired: "No longer pending" }[p.status];
  return (
    <div className="rounded-xl border-2 border-accent/40 p-3" role="group" aria-label="Confirm action" data-testid="proposal-card">
      <div className="text-xs uppercase tracking-wide text-muted">Needs your confirmation · {p.tool}</div>
      <p className="mt-1 text-sm font-medium">{p.summary}</p>
      {p.args && (
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 text-xs">
          {Object.entries(p.args).map(([k, v]) => (
            <div key={k} className="contents">
              <dt className="text-muted">{k}</dt>
              <dd className="font-mono">{typeof v === "object" ? JSON.stringify(v) : String(v)}</dd>
            </div>
          ))}
        </dl>
      )}
      {p.status === "pending" ? (
        <div className="mt-3 flex gap-2">
          <button
            disabled={busy}
            onClick={() => onDecide(p, "approve")}
            className="rounded-md bg-accent px-3 py-1.5 text-sm font-medium text-white disabled:opacity-50"
          >
            Approve
          </button>
          <button
            disabled={busy}
            onClick={() => onDecide(p, "reject")}
            className="rounded-md border border-border px-3 py-1.5 text-sm disabled:opacity-50"
          >
            Reject
          </button>
        </div>
      ) : (
        <p className="mt-2 text-xs text-muted">{label}</p>
      )}
    </div>
  );
}
