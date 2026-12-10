"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { useEffect, useState } from "react";

import { api, authPost } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Dashboard" },
  { href: "/chat", label: "Chat" },
  { href: "/documents", label: "Documents" },
  { href: "/memories", label: "Memory" },
];

export function Nav() {
  const path = usePathname();
  const [admin, setAdmin] = useState(false);
  useEffect(() => {
    api<{ is_admin: boolean }>("/auth/me")
      .then((me) => setAdmin(me.is_admin))
      .catch(() => undefined);
  }, []);
  const links = admin ? [...LINKS, { href: "/admin", label: "Usage" }] : LINKS;
  return (
    <header className="border-b border-border">
      <nav className="mx-auto flex max-w-6xl items-center gap-1 px-4 py-2" aria-label="Main">
        <span className="mr-4 font-semibold tracking-tight">FinPilot</span>
        {links.map((l) => {
          const active = l.href === "/" ? path === "/" : path.startsWith(l.href);
          return (
            <Link
              key={l.href}
              href={l.href}
              aria-current={active ? "page" : undefined}
              className={`rounded-md px-3 py-1.5 text-sm ${active ? "bg-panel font-medium" : "text-muted hover:text-foreground"}`}
            >
              {l.label}
            </Link>
          );
        })}
        <button
          className="ml-auto rounded-md px-3 py-1.5 text-sm text-muted hover:text-foreground"
          onClick={async () => {
            await authPost("logout").catch(() => undefined);
            // full reload on purpose: drop all client state of the signed-out user
            // eslint-disable-next-line @next/next/no-location-assign-relative-destination
            window.location.href = "/login";
          }}
        >
          Sign out
        </button>
      </nav>
    </header>
  );
}
