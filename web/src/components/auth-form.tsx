"use client";

import Link from "next/link";
import { useState } from "react";

import { ApiError, authPost } from "@/lib/api";

export function AuthForm({ mode }: { mode: "login" | "register" }) {
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  async function onSubmit(e: React.FormEvent<HTMLFormElement>) {
    e.preventDefault();
    const form = new FormData(e.currentTarget);
    setBusy(true);
    setError(null);
    try {
      await authPost(mode, Object.fromEntries(form.entries()));
      const next = new URLSearchParams(window.location.search).get("next");
      window.location.href = next && next.startsWith("/") && !next.startsWith("//") ? next : "/";
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Something went wrong");
      setBusy(false);
    }
  }

  return (
    <main className="mx-auto flex w-full max-w-sm flex-1 flex-col justify-center gap-6 px-6 py-16">
      <div>
        <h1 className="text-2xl font-semibold tracking-tight">FinPilot</h1>
        <p className="text-sm text-muted">
          {mode === "login" ? "Sign in to your account" : "Create your account"}
        </p>
      </div>
      <form onSubmit={onSubmit} className="flex flex-col gap-3">
        {mode === "register" && (
          <label className="flex flex-col gap-1 text-sm">
            Name
            <input name="display_name" required className="rounded-md border border-border bg-background px-3 py-2" />
          </label>
        )}
        <label className="flex flex-col gap-1 text-sm">
          Email
          <input name="email" type="email" required autoComplete="email" className="rounded-md border border-border bg-background px-3 py-2" />
        </label>
        <label className="flex flex-col gap-1 text-sm">
          Password
          <input
            name="password"
            type="password"
            required
            minLength={mode === "register" ? 10 : undefined}
            autoComplete={mode === "login" ? "current-password" : "new-password"}
            className="rounded-md border border-border bg-background px-3 py-2"
          />
        </label>
        {error && (
          <p role="alert" className="text-sm text-critical">
            {error}
          </p>
        )}
        <button
          type="submit"
          disabled={busy}
          className="rounded-md bg-accent px-3 py-2 text-sm font-medium text-white disabled:opacity-60"
        >
          {busy ? "Please wait…" : mode === "login" ? "Sign in" : "Create account"}
        </button>
      </form>
      <p className="text-sm text-muted">
        {mode === "login" ? (
          <>
            No account? <Link className="underline" href="/register">Create one</Link>
          </>
        ) : (
          <>
            Already registered? <Link className="underline" href="/login">Sign in</Link>
          </>
        )}
      </p>
    </main>
  );
}
