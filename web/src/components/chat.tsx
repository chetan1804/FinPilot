"use client";

import { useCallback, useEffect, useRef, useState } from "react";

import {
  Bot,
  Check,
  ChevronRight,
  CircleAlert,
  CircleCheck,
  Database,
  LoaderCircle,
  MessageSquare,
  Plus,
  Repeat,
  Send,
  ShieldCheck,
  Sparkles,
  Square,
  Target,
  Trash2,
  TriangleAlert,
  Wallet,
  X,
} from "lucide-react";

import { UiBlock } from "@/components/charts";
import { Badge, Button, buttonClass, cx } from "@/components/ui";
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
    const params = new URLSearchParams(window.location.search);
    const q = params.get("q");
    if (q) {
      // prefill from a dashboard suggestion, then drop it from the URL
      Promise.resolve(q).then(setInput);
      const url = new URL(window.location.href);
      url.searchParams.delete("q");
      window.history.replaceState(null, "", url);
    }
    const t = params.get("t");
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

  const newChat = () => {
    setThreadId(null);
    setMessages([]);
    setThreadInUrl(null);
  };

  return (
    <div className="-my-2 grid h-[calc(100vh-7rem)] min-h-[520px] flex-1 gap-5 lg:h-[calc(100vh-4rem)] md:grid-cols-[240px_1fr]">
      <aside className="hidden flex-col gap-3 md:flex" aria-label="Conversations">
        <button className={buttonClass("secondary")} onClick={newChat}>
          <Plus className="h-4 w-4" aria-hidden />
          New chat
        </button>
        <p className="px-1 text-[11px] font-medium uppercase tracking-wide text-muted">Recent</p>
        <ul className="-mx-1 flex flex-col gap-0.5 overflow-y-auto px-1">
          {threads.map((t) => (
            <li key={t.id} className="group flex items-center rounded-lg hover:bg-panel">
              <button
                onClick={() => openThread(t.id)}
                className={cx(
                  "flex min-w-0 flex-1 items-center gap-2 rounded-lg px-2.5 py-2 text-left text-sm",
                  t.id === threadId ? "bg-brand-soft font-medium text-brand" : "text-muted group-hover:text-foreground",
                )}
              >
                <MessageSquare className="h-3.5 w-3.5 shrink-0" aria-hidden />
                <span className="truncate">{t.title}</span>
              </button>
              <button
                aria-label={`Delete ${t.title}`}
                onClick={() => removeThread(t.id)}
                className="mr-1 rounded p-1 text-muted opacity-0 hover:text-critical focus:opacity-100 group-hover:opacity-100"
              >
                <Trash2 className="h-3.5 w-3.5" aria-hidden />
              </button>
            </li>
          ))}
          {!threads.length && <li className="px-2.5 py-2 text-xs text-muted">No conversations yet.</li>}
        </ul>
      </aside>

      <section className="flex min-h-0 flex-col overflow-hidden rounded-2xl border border-border bg-card shadow-card">
        <div className="flex items-center justify-between gap-2 border-b border-border px-4 py-2.5">
          <div className="flex items-center gap-2 text-sm font-medium">
            <button aria-label="New chat" className="rounded-md p-1 text-muted hover:bg-panel md:hidden" onClick={newChat}>
              <Plus className="h-4 w-4" aria-hidden />
            </button>
            <Bot className="h-4 w-4 text-brand" aria-hidden />
            <span className="truncate">{threads.find((t) => t.id === threadId)?.title ?? "New conversation"}</span>
          </div>
          <label className="flex shrink-0 items-center gap-2 text-xs text-muted">
            <input type="checkbox" className="accent-[var(--brand)]" checked={showSteps} onChange={(e) => setShowSteps(e.target.checked)} />
            Show steps
          </label>
        </div>
        <div className="flex flex-1 flex-col gap-5 overflow-y-auto px-4 py-5 sm:px-6" aria-live="polite">
          {!messages.length && (
            <div className="m-auto flex max-w-lg flex-col items-center text-center">
              <span className="mb-3 rounded-2xl bg-brand-soft p-3 text-brand">
                <Sparkles className="h-6 w-6" aria-hidden />
              </span>
              <h2 className="text-lg font-semibold">What would you like to know?</h2>
              <p className="mb-5 mt-1 text-sm text-muted">
                Every number is computed from your own transactions and cited. Changes always wait for your approval.
              </p>
              <div className="grid w-full gap-2 sm:grid-cols-2">
                {SUGGESTIONS.map(({ icon: Icon, text }) => (
                  <button
                    key={text}
                    onClick={() => setInput(text)}
                    className="flex items-center gap-2 rounded-xl border border-border bg-background px-3 py-2.5 text-left text-sm transition-colors hover:border-brand hover:text-brand"
                  >
                    <Icon className="h-4 w-4 shrink-0 text-muted" aria-hidden />
                    {text}
                  </button>
                ))}
              </div>
            </div>
          )}
          {messages.map((m) => (
            <Message key={m.id} m={m} showSteps={showSteps} busy={busy} onDecide={decide} />
          ))}
          <div ref={bottomRef} />
        </div>
        {error && <p className="px-4 text-sm text-critical">{error}</p>}
        <form onSubmit={send} className="border-t border-border p-3">
          <div className="flex items-end gap-2 rounded-xl border border-border bg-background p-2 focus-within:border-brand focus-within:ring-2 focus-within:ring-brand/20">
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
              rows={1}
              maxLength={4000}
              placeholder="Ask about your spending, budgets or goals…"
              className="max-h-40 min-h-9 flex-1 resize-none bg-transparent px-2 py-2 text-sm outline-none [field-sizing:content] placeholder:text-muted"
            />
            {busy ? (
              <Button type="button" variant="secondary" onClick={() => abortRef.current?.abort()}>
                <Square className="h-3.5 w-3.5" aria-hidden />
                Stop
              </Button>
            ) : (
              <Button type="submit" disabled={!input.trim()}>
                <Send className="h-3.5 w-3.5" aria-hidden />
                Send
              </Button>
            )}
          </div>
          <p className="mt-1.5 px-1 text-[11px] text-muted">Enter to send · Shift+Enter for a new line · Not investment advice</p>
        </form>
      </section>
    </div>
  );
}

const SUGGESTIONS = [
  { icon: Wallet, text: "How much did I spend last month?" },
  { icon: Repeat, text: "Which subscriptions am I paying for?" },
  { icon: Target, text: "Set a dining budget of 6000" },
  { icon: TriangleAlert, text: "Was I charged twice for anything?" },
];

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
      <div
        className="rise ml-auto max-w-[80%] whitespace-pre-wrap rounded-2xl rounded-br-md bg-brand px-4 py-2.5 text-sm text-brand-fg"
        data-testid="user-message"
      >
        {m.content}
      </div>
    );
  }
  const current = [...m.steps].reverse().find((s) => s.kind === "node") as { node: string } | undefined;
  return (
    <div className="rise flex gap-3" data-testid="assistant-message">
      <span className="mt-0.5 grid h-7 w-7 shrink-0 place-items-center rounded-full bg-brand-soft text-brand">
        <Bot className="h-4 w-4" aria-hidden />
      </span>
      <div className="flex min-w-0 max-w-[92%] flex-1 flex-col gap-2.5">
        {showSteps && m.steps.some((s) => s.kind !== "node") && <StepsPanel steps={m.steps} />}
        {m.streaming && !m.content && (
          <p className="flex items-center gap-2 text-sm text-muted" role="status">
            <LoaderCircle className="h-4 w-4 animate-spin" aria-hidden />
            {NODE_LABELS[current?.node ?? ""] ?? "Thinking"}…
          </p>
        )}
        {m.ui.map((ui, i) => (
          <div key={i} className="rounded-xl border border-border bg-background p-3">
            <UiBlock ui={ui} />
          </div>
        ))}
        {m.content && <div className="whitespace-pre-wrap text-sm leading-relaxed">{m.content}</div>}
        {m.error && <p className="rounded-lg bg-critical-soft px-3 py-2 text-sm text-critical">{m.error}</p>}
        {m.proposal && <ProposalCard p={m.proposal} busy={busy} onDecide={onDecide} />}
        {!!m.citations.length && (
          <div className="flex flex-wrap items-center gap-1" aria-label="Sources">
            {m.citations.map((c) => (
              <span
                key={c.id}
                title={c.id}
                className="inline-flex items-center gap-1 rounded-full border border-border bg-background px-2 py-0.5 text-[11px] text-muted"
              >
                <Database className="h-3 w-3" aria-hidden />
                {c.label}
              </span>
            ))}
          </div>
        )}
        {m.done && (
          <p className="flex flex-wrap items-center gap-1.5 text-[11px] text-muted" data-testid="turn-meta">
            {m.done.outcome === "ok" && m.done.grounded && (
              <ShieldCheck className="h-3.5 w-3.5 text-good" aria-hidden />
            )}
            {m.done.route && m.done.route !== "none" ? `${m.done.route} · ` : ""}
            {m.done.cached ? "cached · " : ""}
            {m.done.outcome === "ok" && m.done.grounded ? "numbers verified · " : ""}
            {m.done.outcome === "blocked" ? "declined by policy · " : ""}
            {m.done.latency_ms ? `${(m.done.latency_ms / 1000).toFixed(1)}s` : ""}
          </p>
        )}
      </div>
    </div>
  );
}

function StepsPanel({ steps }: { steps: Step[] }) {
  const items = steps.filter((s) => s.kind !== "node");
  return (
    <details className="group rounded-xl border border-border bg-background px-3 py-2 text-xs" open>
      <summary className="flex cursor-pointer list-none items-center gap-1.5 text-muted">
        <ChevronRight className="h-3.5 w-3.5 transition-transform group-open:rotate-90" aria-hidden />
        Steps ({items.length})
      </summary>
      <ol className="mt-2 flex flex-col gap-1.5 border-l border-border pl-3" data-testid="steps">
        {items.map((s, i) =>
          s.kind === "plan" ? (
            <li key={i} className="text-muted">
              Step {s.index + 1}/{s.of} · <span className="font-medium text-foreground">{s.agent}</span>: {s.instruction}
            </li>
          ) : s.kind === "tool" ? (
            <li key={i} className="flex flex-wrap items-center gap-1.5">
              {s.ok === undefined ? (
                <LoaderCircle className="h-3.5 w-3.5 animate-spin text-muted" aria-label="running" />
              ) : s.ok ? (
                <CircleCheck className="h-3.5 w-3.5 text-good" aria-label="ok" />
              ) : (
                <CircleAlert className="h-3.5 w-3.5 text-critical" aria-label="failed" />
              )}
              <code className="rounded bg-panel px-1 font-mono">{s.tool}</code>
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
  const tone = { pending: "brand", approved: "good", rejected: "neutral", expired: "neutral" } as const;
  return (
    <div
      className={cx(
        "rounded-xl border p-4",
        p.status === "pending" ? "border-brand/40 bg-brand-soft/50" : "border-border bg-background",
      )}
      role="group"
      aria-label="Confirm action"
      data-testid="proposal-card"
    >
      <div className="flex items-center gap-2 text-xs text-muted">
        <ShieldCheck className="h-4 w-4 text-brand" aria-hidden />
        Needs your confirmation · <code className="font-mono">{p.tool}</code>
      </div>
      <p className="mt-1.5 text-sm font-medium">{p.summary}</p>
      {p.args && Object.keys(p.args).length > 0 && (
        <dl className="mt-2 grid grid-cols-[auto_1fr] gap-x-3 gap-y-0.5 text-xs">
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
          <Button size="sm" disabled={busy} onClick={() => onDecide(p, "approve")}>
            <Check className="h-3.5 w-3.5" aria-hidden />
            Approve
          </Button>
          <Button size="sm" variant="secondary" disabled={busy} onClick={() => onDecide(p, "reject")}>
            <X className="h-3.5 w-3.5" aria-hidden />
            Reject
          </Button>
        </div>
      ) : (
        <Badge tone={tone[p.status]} className="mt-3">
          {label}
        </Badge>
      )}
    </div>
  );
}
