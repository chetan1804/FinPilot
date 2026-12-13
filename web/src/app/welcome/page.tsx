import {
  ArrowRight,
  Bot,
  Brain,
  Database,
  FileText,
  Gauge,
  Lock,
  Receipt,
  Repeat,
  ShieldCheck,
  Sparkles,
  TriangleAlert,
} from "lucide-react";
import Link from "next/link";

import { ThemeToggle } from "@/components/theme-toggle";
import { Logo, buttonClass } from "@/components/ui";
import { BRAND } from "@/lib/brand";

export const metadata = {
  title: { absolute: `${BRAND.name} · ${BRAND.tagline}` },
  description:
    "Ask questions about your own bank data and get grounded, cited answers. Runs locally on open models.",
};

const FEATURES = [
  {
    icon: Bot,
    title: "Multi-agent reasoning",
    text: "A supervisor routes each question to specialist agents (analyst, planner, categorizer, knowledge, documents), with a critic checking every answer.",
  },
  {
    icon: ShieldCheck,
    title: "Numbers you can trust",
    text: "Every figure in an answer is computed by a deterministic tool and cited. Numbers no tool produced are rejected before you see them.",
  },
  {
    icon: Database,
    title: "Safe Text-to-SQL",
    text: "Validated single-SELECT queries on allow-listed views, executed under Postgres row-level security by a read-only role.",
  },
  {
    icon: Repeat,
    title: "Subscriptions & anomalies",
    text: "Detects recurring charges, price hikes, duplicates and unusual spending with classic ML: robust z-scores and IsolationForest.",
  },
  {
    icon: Receipt,
    title: "Receipts to transactions",
    text: "A vision model reads merchant, date, total and line items, with calibrated per-field confidence flagging what needs a second look.",
  },
  {
    icon: Brain,
    title: "Memory you control",
    text: "Remembers preferences, goals and corrections from your chats. See everything it knows and delete it in one click.",
  },
  {
    icon: FileText,
    title: "Grounded knowledge",
    text: "Hybrid retrieval (pgvector + full-text, fused with RRF, then reranked) over Indian personal-finance rules and your own documents.",
  },
  {
    icon: Lock,
    title: "Private by design",
    text: "Runs fully local on Ollama. PAN, Aadhaar, UPI IDs and account numbers are masked before any cloud model call.",
  },
  {
    icon: TriangleAlert,
    title: "Guardrails",
    text: "Prompt- and document-injection defence, refusal of personalised investment advice, and output checks on every turn.",
  },
];

/** From the latest local eval runs (evals/results/*-latest.json). */
const METRICS = [
  { value: "86.7%", label: "end-to-end QA accuracy" },
  { value: "91.8%", label: "answers fully grounded" },
  { value: "95%", label: "supervisor routing accuracy" },
  { value: "100%", label: "PII masking recall" },
];

const STACK = ["Next.js 16", "FastAPI", "LangGraph", "LiteLLM", "Postgres + pgvector", "Redis", "Ollama", "OpenTelemetry", "Terraform"];

function ProductPreview() {
  return (
    <div className="rounded-2xl border border-border bg-card p-4 shadow-xl shadow-brand/5 sm:p-5" aria-hidden>
      <div className="mb-4 flex items-center gap-1.5">
        <span className="h-2.5 w-2.5 rounded-full bg-critical/60" />
        <span className="h-2.5 w-2.5 rounded-full bg-warn/60" />
        <span className="h-2.5 w-2.5 rounded-full bg-good/60" />
      </div>
      <div className="ml-auto w-fit rounded-2xl rounded-br-md bg-brand px-4 py-2 text-sm text-brand-fg">Why was October so expensive?</div>
      <div className="mt-4 flex gap-3">
        <span className="grid h-7 w-7 shrink-0 place-items-center rounded-full bg-brand-soft text-brand">
          <Bot className="h-4 w-4" />
        </span>
        <div className="flex-1 space-y-3">
          <div className="rounded-xl border border-border bg-background p-3 text-xs">
            <p className="mb-2 font-medium">October vs September</p>
            {[
              ["Travel", 92, "+₹14,200"],
              ["Shopping", 58, "+₹6,850"],
              ["Food & Dining", 34, "+₹2,100"],
            ].map(([label, w, delta]) => (
              <div key={label as string} className="mb-1.5 flex items-center gap-2">
                <span className="w-24 shrink-0 text-muted">{label}</span>
                <span className="h-3 rounded-sm bg-[var(--series-1)]" style={{ width: `${w}%` }} />
                <span className="shrink-0 tabular">{delta}</span>
              </div>
            ))}
          </div>
          <p className="text-sm leading-relaxed">
            You spent <b>₹23,150 more</b> than in September. Most of it was a Goa trip (₹14,200 on flights and hotels).
          </p>
          <p className="flex items-center gap-1.5 text-[11px] text-muted">
            <ShieldCheck className="h-3.5 w-3.5 text-good" /> insights · numbers verified · 2.4s
          </p>
        </div>
      </div>
    </div>
  );
}

export default function Welcome() {
  return (
    <div className="flex flex-1 flex-col">
      <header className="sticky top-0 z-20 border-b border-border/60 bg-background/80 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between px-6 py-3">
          <Logo />
          <nav className="flex items-center gap-2">
            <ThemeToggle />
            <Link href="/login" className={buttonClass("ghost")}>
              Sign in
            </Link>
            <Link href="/register" className={buttonClass("primary")}>
              Get started
            </Link>
          </nav>
        </div>
      </header>

      <main className="flex-1">
        <section className="relative overflow-hidden">
          <div
            className="pointer-events-none absolute inset-x-0 -top-40 mx-auto h-96 max-w-3xl rounded-full bg-brand/15 blur-3xl"
            aria-hidden
          />
          <div className="relative mx-auto grid max-w-6xl items-center gap-12 px-6 py-16 lg:grid-cols-2 lg:py-24">
            <div className="rise">
              <span className="inline-flex items-center gap-1.5 rounded-full border border-border bg-card px-3 py-1 text-xs text-muted">
                <Sparkles className="h-3.5 w-3.5 text-brand" aria-hidden />
                Agentic AI for Indian bank data
              </span>
              <h1 className="mt-5 text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
                Ask your money <span className="text-brand">anything.</span>
              </h1>
              <p className="mt-5 max-w-lg text-lg text-muted">
                {BRAND.name} reads your HDFC, ICICI and SBI statements and answers questions like “was I charged twice?” with
                numbers it can prove. Every change waits for your approval.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Link href="/register" className={`${buttonClass("primary")} h-11 px-5`}>
                  Get started <ArrowRight className="h-4 w-4" aria-hidden />
                </Link>
                <Link href="/login" className={`${buttonClass("secondary")} h-11 px-5`}>
                  Sign in
                </Link>
              </div>
              <p className="mt-4 text-xs text-muted">Runs locally on open models · no API keys needed · not investment advice</p>
            </div>
            <ProductPreview />
          </div>
        </section>

        <section className="border-y border-border bg-card">
          <div className="mx-auto grid max-w-6xl grid-cols-2 gap-6 px-6 py-10 md:grid-cols-4">
            {METRICS.map((m) => (
              <div key={m.label}>
                <p className="text-3xl font-semibold tracking-tight text-brand tabular">{m.value}</p>
                <p className="mt-1 text-sm text-muted">{m.label}</p>
              </div>
            ))}
          </div>
          <p className="mx-auto max-w-6xl px-6 pb-6 text-xs text-muted">
            <Gauge className="mr-1 inline h-3.5 w-3.5" aria-hidden />
            Measured by the project&apos;s own evaluation suites on local models, gated in CI.
          </p>
        </section>

        <section className="mx-auto max-w-6xl px-6 py-20">
          <h2 className="text-3xl font-semibold tracking-tight">Built like production software</h2>
          <p className="mt-2 max-w-2xl text-muted">
            Not a chatbot wrapper: agents, classic ML, retrieval and guardrails, each measured and documented.
          </p>
          <div className="mt-10 grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {FEATURES.map(({ icon: Icon, title, text }) => (
              <div key={title} className="rounded-2xl border border-border bg-card p-5 shadow-card transition-transform hover:-translate-y-0.5">
                <span className="inline-flex rounded-lg bg-brand-soft p-2 text-brand">
                  <Icon className="h-5 w-5" aria-hidden />
                </span>
                <h3 className="mt-4 font-semibold">{title}</h3>
                <p className="mt-1.5 text-sm leading-relaxed text-muted">{text}</p>
              </div>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-20">
          <div className="flex flex-col items-start gap-6 rounded-3xl bg-brand p-10 text-brand-fg md:flex-row md:items-center md:justify-between">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">See where your money really goes.</h2>
              <div className="mt-4 flex flex-wrap gap-2">
                {STACK.map((s) => (
                  <span key={s} className="rounded-full bg-white/15 px-3 py-1 text-xs">
                    {s}
                  </span>
                ))}
              </div>
            </div>
            <Link href="/register" className="inline-flex h-11 shrink-0 items-center gap-2 rounded-lg bg-white px-5 text-sm font-medium text-[#14161a]">
              Create your account <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-border">
        <div className="mx-auto flex max-w-6xl flex-wrap items-center justify-between gap-2 px-6 py-6 text-xs text-muted">
          <Logo className="text-sm" />
          <span>Synthetic demo data · not investment advice</span>
        </div>
      </footer>
    </div>
  );
}
