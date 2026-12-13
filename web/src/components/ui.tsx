import type { LucideIcon } from "lucide-react";

import { BRAND } from "@/lib/brand";

/** Small, dependency-free UI primitives shared by every page. */

const cx = (...c: (string | false | null | undefined)[]) => c.filter(Boolean).join(" ");
export { cx };

type ButtonVariant = "primary" | "secondary" | "ghost" | "danger";
const BUTTON: Record<ButtonVariant, string> = {
  primary: "bg-brand text-brand-fg hover:bg-brand-strong shadow-card",
  secondary: "border border-border bg-card hover:bg-panel",
  ghost: "text-muted hover:bg-panel hover:text-foreground",
  danger: "text-muted hover:bg-critical-soft hover:text-critical",
};

export function buttonClass(variant: ButtonVariant = "primary", size: "sm" | "md" = "md") {
  return cx(
    "inline-flex items-center justify-center gap-1.5 rounded-lg font-medium transition-colors",
    "focus-visible:outline-2 focus-visible:outline-offset-2 focus-visible:outline-brand",
    "disabled:pointer-events-none disabled:opacity-50",
    size === "sm" ? "h-8 px-2.5 text-xs" : "h-9 px-3.5 text-sm",
    BUTTON[variant],
  );
}

export function Button({
  variant = "primary",
  size = "md",
  className,
  ...props
}: React.ButtonHTMLAttributes<HTMLButtonElement> & { variant?: ButtonVariant; size?: "sm" | "md" }) {
  return <button {...props} className={cx(buttonClass(variant, size), className)} />;
}

export const inputClass =
  "h-9 rounded-lg border border-border bg-card px-3 text-sm outline-none transition-colors placeholder:text-muted focus:border-brand focus:ring-2 focus:ring-brand/20";

export function Card({
  className,
  children,
  ...props
}: React.HTMLAttributes<HTMLElement> & { as?: "section" | "div" }) {
  return (
    <section {...props} className={cx("rounded-2xl border border-border bg-card p-5 shadow-card", className)}>
      {children}
    </section>
  );
}

export function CardHeader({
  title,
  subtitle,
  icon: Icon,
  action,
}: {
  title: string;
  subtitle?: string;
  icon?: LucideIcon;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-4 flex items-start justify-between gap-3">
      <div className="flex items-start gap-2.5">
        {Icon && (
          <span className="mt-0.5 rounded-lg bg-brand-soft p-1.5 text-brand">
            <Icon className="h-4 w-4" aria-hidden />
          </span>
        )}
        <div>
          <h2 className="text-sm font-semibold">{title}</h2>
          {subtitle && <p className="text-xs text-muted">{subtitle}</p>}
        </div>
      </div>
      {action}
    </div>
  );
}

export function PageHeader({
  title,
  subtitle,
  action,
}: {
  title: string;
  subtitle?: React.ReactNode;
  action?: React.ReactNode;
}) {
  return (
    <div className="mb-6 flex flex-wrap items-end justify-between gap-3">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">{title}</h1>
        {subtitle && <p className="mt-1 max-w-2xl text-sm text-muted">{subtitle}</p>}
      </div>
      {action}
    </div>
  );
}

type Tone = "neutral" | "brand" | "good" | "warn" | "critical";
const BADGE: Record<Tone, string> = {
  neutral: "bg-panel text-muted",
  brand: "bg-brand-soft text-brand",
  good: "bg-good-soft text-good",
  warn: "bg-warn-soft text-warn",
  critical: "bg-critical-soft text-critical",
};

export function Badge({ tone = "neutral", children, className }: { tone?: Tone; children: React.ReactNode; className?: string }) {
  return (
    <span className={cx("inline-flex items-center gap-1 rounded-full px-2 py-0.5 text-[11px] font-medium", BADGE[tone], className)}>
      {children}
    </span>
  );
}

export function Skeleton({ className }: { className?: string }) {
  return <div className={cx("skeleton", className)} aria-hidden />;
}

export function Progress({ value, tone }: { value: number; tone?: "good" | "warn" | "critical" }) {
  const pct = Math.max(0, Math.min(100, value));
  const t = tone ?? (value >= 100 ? "critical" : value >= 80 ? "warn" : "good");
  const color = { good: "bg-good", warn: "bg-warn", critical: "bg-critical" }[t];
  return (
    <div
      className="h-2 w-full overflow-hidden rounded-full bg-panel"
      role="progressbar"
      aria-valuenow={Math.round(value)}
      aria-valuemin={0}
      aria-valuemax={100}
    >
      <div className={cx("h-full rounded-full transition-[width] duration-500", color)} style={{ width: `${pct}%` }} />
    </div>
  );
}

export function EmptyState({
  icon: Icon,
  title,
  children,
}: {
  icon: LucideIcon;
  title: string;
  children?: React.ReactNode;
}) {
  return (
    <div className="flex flex-col items-center gap-2 px-4 py-10 text-center">
      <span className="rounded-full bg-panel p-3 text-muted">
        <Icon className="h-5 w-5" aria-hidden />
      </span>
      <p className="text-sm font-medium">{title}</p>
      {children && <div className="max-w-sm text-sm text-muted">{children}</div>}
    </div>
  );
}

export function Alert({ tone, children }: { tone: "good" | "critical" | "warn"; children: React.ReactNode }) {
  return (
    <p role="alert" className={cx("rounded-lg px-3 py-2 text-sm", BADGE[tone])}>
      {children}
    </p>
  );
}

/** The mark: an "N" drawn as a rising line, its latest point in saffron. Fixed colours in both themes. */
export function LogoMark({ className, inverse = false }: { className?: string; inverse?: boolean }) {
  const { from, to, dot, ring } = BRAND.colors;
  return (
    <span
      className={cx("grid h-7 w-7 shrink-0 place-items-center overflow-hidden rounded-[27%] shadow-card", className)}
      style={{ background: inverse ? "#ffffff" : `linear-gradient(135deg, ${from}, ${to})` }}
      aria-hidden
    >
      <svg viewBox="0 0 64 64" className="h-full w-full">
        <path
          d="M15 46V23l19 18 12-20"
          fill="none"
          stroke={inverse ? ring : "#ffffff"}
          strokeWidth={6.5}
          strokeLinecap="round"
          strokeLinejoin="round"
        />
        <circle cx="46" cy="19" r="6" fill={dot} stroke={inverse ? "#ffffff" : ring} strokeWidth={2.5} />
      </svg>
    </span>
  );
}

/** Mark plus wordmark. `inverse` is for brand-coloured backgrounds (the sign-in panel). */
export function Logo({ className, inverse = false }: { className?: string; inverse?: boolean }) {
  const [first, second] = BRAND.parts;
  return (
    <span className={cx("inline-flex items-center gap-2 font-semibold tracking-tight", className)}>
      <LogoMark inverse={inverse} />
      <span>
        {first}
        <span className={inverse ? "opacity-80" : "text-brand"}>{second}</span>
      </span>
    </span>
  );
}
