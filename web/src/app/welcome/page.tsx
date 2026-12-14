import {
  ArrowRight,
  BadgeCheck,
  Bot,
  CalendarClock,
  ChartPie,
  CircleCheck,
  EyeOff,
  FileSpreadsheet,
  HandCoins,
  Landmark,
  Lock,
  MessageSquareText,
  Receipt,
  ShieldCheck,
  Sparkles,
  Target,
  TrendingUp,
  Umbrella,
  Users,
  Wallet,
} from "lucide-react";
import Link from "next/link";

import { ThemeToggle } from "@/components/theme-toggle";
import { Logo, buttonClass } from "@/components/ui";
import { BRAND } from "@/lib/brand";

export const metadata = {
  title: { absolute: `${BRAND.name} · ${BRAND.tagline}` },
  description: BRAND.description,
};

const STEPS = [
  {
    icon: FileSpreadsheet,
    title: "Bring your data",
    text: "Import bank statements (HDFC, ICICI, SBI or any CSV), your mutual fund CAS from CAMS or KFintech, and receipts. Transactions are sorted into categories for you.",
  },
  {
    icon: MessageSquareText,
    title: "Ask in plain language",
    text: "“Why was October so expensive?” “How much of my 80C is left?” “Can I retire at 55?” Answers come with charts and the exact figures behind them.",
  },
  {
    icon: CircleCheck,
    title: "Decide with confidence",
    text: "Set budgets, goals and plans from the conversation. Nothing in your account changes until you review it and approve.",
  },
];

const FEATURES = [
  {
    icon: ChartPie,
    title: "Spending insights",
    text: "See where your money goes by category and merchant, compare months, and understand what changed.",
  },
  {
    icon: Wallet,
    title: "Budgets and forecasts",
    text: "Monthly budgets per category, with a month-end forecast so you know early when you're heading over.",
  },
  {
    icon: TrendingUp,
    title: "Mutual fund portfolio",
    text: "Value, gains, XIRR, SIPs and asset allocation from your CAS, with NAVs updated daily. See expense ratios, overlap and regular-vs-direct costs.",
  },
  {
    icon: Landmark,
    title: "Tax planning",
    text: "Track 80C, 80D and NPS from your own transactions, compare the old and new regimes, and see capital gains and tax-free harvesting room.",
  },
  {
    icon: Target,
    title: "Goals and retirement",
    text: "The monthly SIP each goal needs, with inflation and yearly step-ups, and whether your retirement corpus is on track.",
  },
  {
    icon: HandCoins,
    title: "Net worth",
    text: "Funds, bank balances, FDs, PPF, EPF, NPS, gold, property and loans in one total, kept up to date with a 12-month trend.",
  },
  {
    icon: CalendarClock,
    title: "Upcoming payments",
    text: "SIPs, EMIs, bills, subscriptions and tax dates for the weeks ahead, with a warning before your balance runs low.",
  },
  {
    icon: Umbrella,
    title: "Insurance and emergency fund",
    text: "Check whether your life and health cover is enough, and how many months your emergency savings would last.",
  },
  {
    icon: Receipt,
    title: "Subscriptions and unusual charges",
    text: "Spot recurring payments, price increases, duplicate charges and spending that's out of the ordinary.",
  },
  {
    icon: Users,
    title: "Family view",
    text: "Combine totals with family members who choose to share a read-only summary. Transactions stay private.",
  },
];

const TRUST = [
  {
    icon: BadgeCheck,
    title: "Figures you can check",
    text: "Every number in an answer is calculated from your own records, never estimated by the AI, and you can see where it came from.",
  },
  {
    icon: ShieldCheck,
    title: "You stay in control",
    text: "Budgets, goals and category changes are only proposals until you approve them. You can see and delete anything the assistant remembers.",
  },
  {
    icon: EyeOff,
    title: "Sensitive details masked",
    text: "PAN, Aadhaar, card and account numbers are masked before any text is sent to an AI model.",
  },
  {
    icon: Lock,
    title: "Your data is yours alone",
    text: "Each account can only ever read its own records, enforced by the database itself. Every connection uses HTTPS.",
  },
];

const FAQ = [
  {
    q: "Is this investment advice?",
    a: `No. ${BRAND.name} explains your own numbers and shows trade-offs, such as prepaying a loan versus investing. It never recommends specific funds, stocks or insurance products. For advice, consult a SEBI-registered investment adviser.`,
  },
  {
    q: "Which banks and statements are supported?",
    a: "Bank statement CSVs from HDFC, ICICI and SBI, plus a generic CSV format for other banks. Mutual funds are imported from the Consolidated Account Statement (CAS) PDF by CAMS or KFintech, or from a CSV. You can also add transactions by hand or from a receipt photo.",
  },
  {
    q: "Do I need to share my bank login?",
    a: `No. ${BRAND.name} never asks for bank or broker credentials. You upload statements you have downloaded yourself.`,
  },
  {
    q: "How is my data used?",
    a: "Only to answer your questions and run the calculations you ask for. Answers are written by an AI model; personal identifiers are masked before any text is sent to it. You can delete documents and remembered details at any time.",
  },
  {
    q: "Is there a usage limit?",
    a: "Each account has a fair-use daily limit on AI questions and receipt scans. Everything else (dashboards, budgets, portfolio, tax and planning pages) works without limits.",
  },
];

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
            <ShieldCheck className="h-3.5 w-3.5 text-good" /> Figures calculated from your transactions
          </p>
        </div>
      </div>
    </div>
  );
}

function SectionHeading({ eyebrow, title, text }: { eyebrow: string; title: string; text: string }) {
  return (
    <div className="max-w-2xl">
      <p className="text-sm font-medium text-brand">{eyebrow}</p>
      <h2 className="mt-2 text-3xl font-semibold tracking-tight">{title}</h2>
      <p className="mt-3 text-muted">{text}</p>
    </div>
  );
}

export default function Welcome() {
  return (
    <div className="flex flex-1 flex-col">
      <header className="sticky top-0 z-20 border-b border-border/60 bg-background/80 backdrop-blur">
        <div className="mx-auto flex max-w-6xl items-center justify-between gap-2 px-4 py-3 sm:px-6">
          <Logo />
          <nav className="flex items-center gap-1 whitespace-nowrap sm:gap-2" aria-label="Main">
            <div className="hidden items-center gap-2 md:flex">
              <a href="#features" className={buttonClass("ghost")}>
                Features
              </a>
              <a href="#faq" className={buttonClass("ghost")}>
                FAQ
              </a>
            </div>
            <ThemeToggle />
            <span className="hidden sm:contents">
              <Link href="/login" className={buttonClass("ghost")}>
                Sign in
              </Link>
            </span>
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
                Your AI money assistant, built for India
              </span>
              <h1 className="mt-5 text-4xl font-semibold leading-tight tracking-tight sm:text-5xl">
                Ask your money <span className="text-brand">anything.</span>
              </h1>
              <p className="mt-5 max-w-lg text-lg text-muted">
                {BRAND.name} brings your bank accounts, mutual funds, tax and goals together, and answers your questions in plain
                language, with the figures to back every answer.
              </p>
              <div className="mt-8 flex flex-wrap gap-3">
                <Link href="/register" className={`${buttonClass("primary")} h-11 px-5`}>
                  Create your free account <ArrowRight className="h-4 w-4" aria-hidden />
                </Link>
                <Link href="/login" className={`${buttonClass("secondary")} h-11 px-5`}>
                  Sign in
                </Link>
              </div>
              <ul className="mt-6 flex flex-wrap gap-x-5 gap-y-2 text-sm text-muted">
                {["No bank login needed", "You approve every change", "Not investment advice"].map((t) => (
                  <li key={t} className="flex items-center gap-1.5">
                    <CircleCheck className="h-4 w-4 text-good" aria-hidden /> {t}
                  </li>
                ))}
              </ul>
            </div>
            <ProductPreview />
          </div>
        </section>

        <section id="how-it-works" className="scroll-mt-20 border-y border-border bg-card">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <SectionHeading
              eyebrow="How it works"
              title="From statements to clear answers in minutes"
              text="No spreadsheets and no formulas. Bring the statements you already have and start asking."
            />
            <ol className="mt-10 grid gap-6 md:grid-cols-3">
              {STEPS.map(({ icon: Icon, title, text }, i) => (
                <li key={title} className="relative rounded-2xl border border-border bg-background p-6">
                  <span className="absolute right-5 top-5 text-sm font-semibold text-muted tabular">0{i + 1}</span>
                  <span className="inline-flex rounded-lg bg-brand-soft p-2 text-brand">
                    <Icon className="h-5 w-5" aria-hidden />
                  </span>
                  <h3 className="mt-4 font-semibold">{title}</h3>
                  <p className="mt-1.5 text-sm leading-relaxed text-muted">{text}</p>
                </li>
              ))}
            </ol>
          </div>
        </section>

        <section id="features" className="mx-auto max-w-6xl scroll-mt-20 px-6 py-20">
          <SectionHeading
            eyebrow="Features"
            title="Everything about your money, in one place"
            text="Day-to-day spending, long-term investing, tax and planning, all working from the same data."
          />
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

        <section id="trust" className="scroll-mt-20 border-y border-border bg-card">
          <div className="mx-auto max-w-6xl px-6 py-20">
            <SectionHeading
              eyebrow="Privacy and trust"
              title="Built to be trusted with your finances"
              text="Clear answers are only useful if they're right, and your data is only safe if it stays yours."
            />
            <div className="mt-10 grid gap-6 sm:grid-cols-2">
              {TRUST.map(({ icon: Icon, title, text }) => (
                <div key={title} className="flex gap-4">
                  <span className="h-fit shrink-0 rounded-lg bg-brand-soft p-2 text-brand">
                    <Icon className="h-5 w-5" aria-hidden />
                  </span>
                  <div>
                    <h3 className="font-semibold">{title}</h3>
                    <p className="mt-1 text-sm leading-relaxed text-muted">{text}</p>
                  </div>
                </div>
              ))}
            </div>
          </div>
        </section>

        <section id="faq" className="mx-auto max-w-3xl scroll-mt-20 px-6 py-20">
          <h2 className="text-center text-3xl font-semibold tracking-tight">Frequently asked questions</h2>
          <div className="mt-10 divide-y divide-border rounded-2xl border border-border bg-card">
            {FAQ.map(({ q, a }) => (
              <details key={q} className="group px-5 py-4 [&_summary::-webkit-details-marker]:hidden">
                <summary className="flex cursor-pointer list-none items-center justify-between gap-4 font-medium">
                  {q}
                  <span className="text-xl leading-none text-muted transition-transform group-open:rotate-45" aria-hidden>
                    +
                  </span>
                </summary>
                <p className="mt-3 text-sm leading-relaxed text-muted">{a}</p>
              </details>
            ))}
          </div>
        </section>

        <section className="mx-auto max-w-6xl px-6 pb-20">
          <div className="flex flex-col items-start gap-6 rounded-3xl bg-brand p-10 text-brand-fg md:flex-row md:items-center md:justify-between">
            <div>
              <h2 className="text-2xl font-semibold tracking-tight">{BRAND.tagline}</h2>
              <p className="mt-2 max-w-xl text-sm opacity-90">
                Create your account, import a statement, and ask your first question in under five minutes.
              </p>
            </div>
            <Link href="/register" className="inline-flex h-11 shrink-0 items-center gap-2 rounded-lg bg-white px-5 text-sm font-medium text-[#14161a]">
              Get started <ArrowRight className="h-4 w-4" aria-hidden />
            </Link>
          </div>
        </section>
      </main>

      <footer className="border-t border-border bg-card">
        <div className="mx-auto max-w-6xl px-6 py-12">
          <div className="grid gap-10 md:grid-cols-[2fr_1fr_1fr]">
            <div>
              <Logo className="text-sm" />
              <p className="mt-3 max-w-sm text-sm text-muted">{BRAND.description}</p>
            </div>
            <nav aria-label="Product">
              <p className="text-sm font-semibold">Product</p>
              <ul className="mt-3 space-y-2 text-sm text-muted">
                <li><a href="#how-it-works" className="hover:text-foreground">How it works</a></li>
                <li><a href="#features" className="hover:text-foreground">Features</a></li>
                <li><a href="#trust" className="hover:text-foreground">Privacy and trust</a></li>
                <li><a href="#faq" className="hover:text-foreground">FAQ</a></li>
              </ul>
            </nav>
            <nav aria-label="Account">
              <p className="text-sm font-semibold">Account</p>
              <ul className="mt-3 space-y-2 text-sm text-muted">
                <li><Link href="/register" className="hover:text-foreground">Create account</Link></li>
                <li><Link href="/login" className="hover:text-foreground">Sign in</Link></li>
              </ul>
            </nav>
          </div>
          <div className="mt-10 border-t border-border pt-6 text-xs leading-relaxed text-muted">
            <p>
              {BRAND.name} provides information and calculations based on the data you provide, for your personal use. It is not a
              SEBI-registered investment adviser and does not provide investment, tax or legal advice. Mutual fund investments are
              subject to market risks; read all scheme-related documents carefully. Please verify important figures and consult a
              qualified professional before making financial decisions.
            </p>
            <p className="mt-4">© {BRAND.since} {BRAND.name}. All rights reserved.</p>
          </div>
        </div>
      </footer>
    </div>
  );
}
