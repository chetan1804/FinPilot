"use client";

import { ArrowLeftRight, Brain, CalendarClock, ChartColumn, ChartPie, FileText, Goal, LayoutDashboard, LifeBuoy, ShieldCheck, Landmark, LogOut, Menu, MessageSquare, ReceiptIndianRupee, Scale, Sunset, Target, Users, X } from "lucide-react";
import Link from "next/link";
import { usePathname } from "next/navigation";
import { Suspense, useEffect, useState } from "react";

import { ThemeToggle } from "@/components/theme-toggle";
import { Logo, cx } from "@/components/ui";
import { api, authPost } from "@/lib/api";

const LINKS = [
  { href: "/", label: "Dashboard", icon: LayoutDashboard },
  { href: "/chat", label: "Chat", icon: MessageSquare },
  { href: "/transactions", label: "Transactions", icon: ArrowLeftRight },
  { href: "/budgets", label: "Budgets & goals", icon: Target },
  { href: "/goals", label: "Goal planner", icon: Goal },
  { href: "/retirement", label: "Retirement", icon: Sunset },
  { href: "/upcoming", label: "Upcoming payments", icon: CalendarClock },
  { href: "/insurance", label: "Insurance", icon: ShieldCheck },
  { href: "/emergency-fund", label: "Emergency fund", icon: LifeBuoy },
  { href: "/portfolio", label: "Portfolio", icon: ChartPie },
  { href: "/net-worth", label: "Net worth", icon: Landmark },
  { href: "/family", label: "Family", icon: Users },
  { href: "/tax", label: "Tax", icon: ReceiptIndianRupee },
  { href: "/what-if", label: "What-if", icon: Scale },
  { href: "/documents", label: "Documents", icon: FileText },
  { href: "/memories", label: "Memory", icon: Brain },
];

type Me = { display_name: string; email: string; is_admin: boolean };

async function signOut() {
  await authPost("logout").catch(() => undefined);
  // full reload on purpose: drop all client state of the signed-out user
  // eslint-disable-next-line @next/next/no-location-assign-relative-destination
  window.location.href = "/login";
}

type NavLinksProps = { admin: boolean; onNavigate?: () => void };

/** The current path is runtime data on dynamic routes (/portfolio/[isin]), so the highlighted
 * links stream in under Suspense; the fallback is the same list with nothing highlighted. */
function NavLinks(props: NavLinksProps) {
  return (
    <Suspense fallback={<LinkList {...props} path={null} />}>
      <ActiveNavLinks {...props} />
    </Suspense>
  );
}

function ActiveNavLinks(props: NavLinksProps) {
  return <LinkList {...props} path={usePathname()} />;
}

function LinkList({ admin, onNavigate, path }: NavLinksProps & { path: string | null }) {
  const links = admin ? [...LINKS, { href: "/admin", label: "Usage", icon: ChartColumn }] : LINKS;
  return (
    <ul className="flex flex-col gap-0.5">
      {links.map(({ href, label, icon: Icon }) => {
        const active = path !== null && (href === "/" ? path === "/" : path.startsWith(href));
        return (
          <li key={href}>
            <Link
              href={href}
              onClick={onNavigate}
              aria-current={active ? "page" : undefined}
              className={cx(
                "flex items-center gap-2.5 rounded-lg px-3 py-2 text-sm transition-colors",
                active ? "bg-brand-soft font-medium text-brand" : "text-muted hover:bg-panel hover:text-foreground",
              )}
            >
              <Icon className="h-4 w-4 shrink-0" aria-hidden />
              {label}
            </Link>
          </li>
        );
      })}
    </ul>
  );
}

function UserCard({ me }: { me: Me | null }) {
  const initials = (me?.display_name ?? "?")
    .split(/\s+/)
    .map((w) => w[0])
    .slice(0, 2)
    .join("")
    .toUpperCase();
  return (
    <div className="flex items-center gap-2.5 rounded-xl border border-border bg-card p-2.5">
      <span className="grid h-8 w-8 shrink-0 place-items-center rounded-full bg-brand-soft text-xs font-semibold text-brand">
        {initials}
      </span>
      <div className="min-w-0 flex-1">
        <p className="truncate text-sm font-medium">{me?.display_name ?? "…"}</p>
        <p className="truncate text-xs text-muted">{me?.email ?? ""}</p>
      </div>
      <button
        onClick={signOut}
        aria-label="Sign out"
        title="Sign out"
        className="rounded-md p-1.5 text-muted hover:bg-panel hover:text-critical"
      >
        <LogOut className="h-4 w-4" aria-hidden />
      </button>
    </div>
  );
}

/** Sidebar on desktop; a top bar with a slide-over menu on small screens. Links render once. */
export function Nav() {
  const [me, setMe] = useState<Me | null>(null);
  const [open, setOpen] = useState(false);
  const [wide, setWide] = useState(true);

  useEffect(() => {
    api<Me>("/auth/me")
      .then(setMe)
      .catch(() => undefined);
    const mq = window.matchMedia("(min-width: 1024px)");
    const sync = () => {
      setWide(mq.matches);
      if (mq.matches) setOpen(false);
    };
    sync();
    mq.addEventListener("change", sync);
    return () => mq.removeEventListener("change", sync);
  }, []);

  const admin = Boolean(me?.is_admin);
  const panel = (
    <nav aria-label="Main" className="flex h-full flex-col gap-6 p-4">
      <div className="flex items-center justify-between px-1">
        <Link href="/" onClick={() => setOpen(false)}>
          <Logo />
        </Link>
        <div className="flex items-center gap-1">
          <ThemeToggle />
          {!wide && (
            <button aria-label="Close menu" className="rounded-md p-1.5 text-muted hover:bg-panel" onClick={() => setOpen(false)}>
              <X className="h-4 w-4" aria-hidden />
            </button>
          )}
        </div>
      </div>
      <NavLinks admin={admin} onNavigate={() => setOpen(false)} />
      <div className="mt-auto">
        <UserCard me={me} />
      </div>
    </nav>
  );

  return (
    <>
      <header className="sticky top-0 z-30 flex items-center justify-between border-b border-border bg-background/80 px-4 py-2.5 backdrop-blur lg:hidden">
        <button aria-label="Open menu" className="rounded-md p-1.5 hover:bg-panel" onClick={() => setOpen(true)}>
          <Menu className="h-5 w-5" aria-hidden />
        </button>
        <Logo />
        <span className="w-8" />
      </header>
      {wide ? (
        <aside className="sticky top-0 hidden h-screen w-64 shrink-0 border-r border-border bg-background lg:block">{panel}</aside>
      ) : (
        open && (
          <div className="fixed inset-0 z-40 lg:hidden">
            <button aria-label="Close menu" className="absolute inset-0 bg-black/40" onClick={() => setOpen(false)} />
            <aside className="rise absolute inset-y-0 left-0 w-72 border-r border-border bg-background shadow-xl">{panel}</aside>
          </div>
        )
      )}
    </>
  );
}
