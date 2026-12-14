"use client";

import { Lock, ShieldCheck, Sparkles } from "lucide-react";
import Link from "next/link";
import { useState } from "react";

import { ThemeToggle } from "@/components/theme-toggle";
import { Alert, Button, Logo, inputClass } from "@/components/ui";
import { ApiError, authPost } from "@/lib/api";
import { BRAND } from "@/lib/brand";

/** Optional one-click demo login for public deployments (synthetic seed user only). */
const DEMO_EMAIL = process.env.NEXT_PUBLIC_DEMO_EMAIL;
const DEMO_PASSWORD = process.env.NEXT_PUBLIC_DEMO_PASSWORD;

const POINTS = [
  { icon: Sparkles, text: "Ask in plain language and get answers calculated from your own transactions." },
  { icon: ShieldCheck, text: "Every figure comes from your records, and nothing changes until you approve it." },
  { icon: Lock, text: "PAN, Aadhaar, card and account numbers are masked before any text is sent to an AI model." },
];

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function submit(values: Record<string, FormDataEntryValue>) {
    setBusy(true);
    setError(null);
    try {
      await authPost(mode, values);
      const next = new URLSearchParams(window.location.search).get("next");
      window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
      setBusy(false);
    }
  }

  return (
    <div className="grid min-h-screen flex-1 lg:grid-cols-2">
      <aside className="relative hidden overflow-hidden bg-brand p-10 text-brand-fg lg:flex lg:flex-col">
        <div
          className="pointer-events-none absolute -right-32 -top-32 h-96 w-96 rounded-full bg-white/10 blur-2xl"
          aria-hidden
        />
        <div className="pointer-events-none absolute -bottom-40 -left-20 h-96 w-96 rounded-full bg-black/10 blur-2xl" aria-hidden />
        <Link href="/welcome" className="relative">
          <Logo inverse />
        </Link>
        <div className="relative mt-auto max-w-md">
          <h2 className="text-3xl font-semibold leading-tight tracking-tight">Your money, clearly explained.</h2>
          <ul className="mt-8 flex flex-col gap-4">
            {POINTS.map(({ icon: Icon, text }) => (
              <li key={text} className="flex gap-3 text-sm opacity-90">
                <span className="mt-0.5 rounded-lg bg-white/15 p-1.5">
                  <Icon className="h-4 w-4" aria-hidden />
                </span>
                {text}
              </li>
            ))}
          </ul>
        </div>
        <p className="relative mt-10 text-xs opacity-70">
          Not investment advice. © {BRAND.since} {BRAND.name}. All rights reserved.
        </p>
      </aside>

      <main className="relative flex flex-col justify-center px-6 py-16">
        <ThemeToggle className="absolute right-4 top-4" />
        <div className="mx-auto flex w-full max-w-sm flex-col gap-6">
          <div>
            <Link href="/welcome" className="lg:hidden">
              <Logo className="mb-6" />
            </Link>
            <h1 className="text-2xl font-semibold tracking-tight">{mode === "login" ? "Welcome back" : "Create your account"}</h1>
            <p className="mt-1 text-sm text-muted">
              {mode === "login" ? `Sign in to your ${BRAND.name} account` : "Bring your statements and start asking in minutes"}
            </p>
          </div>
          <form
            onSubmit={(e) => {
              e.preventDefault();
              submit(Object.fromEntries(new FormData(e.currentTarget).entries()));
            }}
            className="flex flex-col gap-4"
          >
            {mode === "register" && (
              <label className="flex flex-col gap-1.5 text-sm font-medium">
                Name
                <input name="display_name" required autoComplete="name" className={inputClass} />
              </label>
            )}
            <label className="flex flex-col gap-1.5 text-sm font-medium">
              Email
              <input name="email" type="email" required autoComplete="email" placeholder="you@example.com" className={inputClass} />
            </label>
            <label className="flex flex-col gap-1.5 text-sm font-medium">
              Password
              <input
                name="password"
                type="password"
                required
                minLength={mode === "register" ? 10 : undefined}
                autoComplete={mode === "login" ? "current-password" : "new-password"}
                className={inputClass}
              />
              {mode === "register" && <span className="text-xs font-normal text-muted">At least 10 characters.</span>}
            </label>
            {error && <Alert tone="critical">{error}</Alert>}
            <Button type="submit" disabled={busy} className="h-10">
              {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
            </Button>
            {mode === "login" && DEMO_EMAIL && DEMO_PASSWORD && (
              <Button
                type="button"
                variant="secondary"
                disabled={busy}
                className="h-10"
                onClick={() => submit({ email: DEMO_EMAIL, password: DEMO_PASSWORD })}
              >
                <Sparkles className="h-4 w-4 text-brand" aria-hidden />
                Try the demo account
              </Button>
            )}
          </form>
          <p className="text-sm text-muted">
            {mode === "login" ? (
              <>
                No account?{" "}
                <Link className="font-medium text-brand hover:underline" href="/register">
                  Create one
                </Link>
              </>
            ) : (
              <>
                Already registered?{" "}
                <Link className="font-medium text-brand hover:underline" href="/login">
                  Sign in
                </Link>
              </>
            )}
          </p>
        </div>
      </main>
    </div>
  );
}
