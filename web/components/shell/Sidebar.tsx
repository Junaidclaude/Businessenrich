"use client";

import Link from "next/link";
import { usePathname } from "next/navigation";
import { signOut } from "@/app/actions";

// Fixed dark sidebar: every section is always visible (pages that are not built yet are shown as "soon").
type Item = { href: string; label: string; icon: keyof typeof ICONS; soon?: boolean };

const WORKSPACE: Item[] = [
  { href: "/home", label: "Home", icon: "home" },
  { href: "/companies", label: "Companies", icon: "building" },
  { href: "/domains", label: "Domains", icon: "globe" },
  { href: "/people", label: "People", icon: "users" },
  { href: "/lists", label: "Lists", icon: "list" },
  { href: "/dashboard", label: "Dashboard", icon: "chart" },
];
const ADMIN: Item[] = [
  { href: "/admin/collect", label: "Collect", icon: "grid" },
  { href: "/admin/keywords", label: "Keywords", icon: "tag" },
  { href: "/admin/category-list", label: "Category list", icon: "list" },
  { href: "/admin/jobs", label: "Jobs", icon: "play" },
  { href: "/admin/emails", label: "Email check", icon: "mail" },
  { href: "/admin/people-finder", label: "People finder", icon: "users" },
  { href: "/admin/review", label: "Review queue", icon: "merge" },
  { href: "/admin/conflicts", label: "Conflicts", icon: "alert" },
  { href: "/admin/settings", label: "Settings", icon: "cog" },
];

const ICONS = {
  home: "M3 10.5 12 3l9 7.5V20a1 1 0 0 1-1 1h-5v-6h-6v6H4a1 1 0 0 1-1-1v-9.5z",
  building: "M4 21V5a2 2 0 0 1 2-2h8a2 2 0 0 1 2 2v16M16 9h2a2 2 0 0 1 2 2v10M3 21h18M8 7h4M8 11h4M8 15h4",
  users: "M16 21v-2a4 4 0 0 0-4-4H6a4 4 0 0 0-4 4v2M9 11a4 4 0 1 0 0-8 4 4 0 0 0 0 8M22 21v-2a4 4 0 0 0-3-3.9M16 3.1a4 4 0 0 1 0 7.8",
  chart: "M3 3v18h18M7 15l4-4 3 3 5-6",
  list: "M9 6h12M9 12h12M9 18h12M4 6h.01M4 12h.01M4 18h.01",
  grid: "M3 3h7v7H3zM14 3h7v7h-7zM3 14h7v7H3zM14 14h7v7h-7z",
  map: "M9 4 3 6v14l6-2 6 2 6-2V4l-6 2-6-2zM9 4v14M15 6v14",
  globe: "M12 21a9 9 0 1 0 0-18 9 9 0 0 0 0 18zM3.6 9h16.8M3.6 15h16.8M12 3c2.5 2.4 2.5 15.6 0 18M12 3c-2.5 2.4-2.5 15.6 0 18",
  tag: "M20.6 13.4 13.4 20.6a2 2 0 0 1-2.8 0L3 13V3h10l7.6 7.6a2 2 0 0 1 0 2.8zM7.5 7.5h.01",
  play: "M5 3l14 9-14 9V3z",
  mail: "M4 5h16a1 1 0 0 1 1 1v12a1 1 0 0 1-1 1H4a1 1 0 0 1-1-1V6a1 1 0 0 1 1-1zM3 7l9 6 9-6",
  merge: "M8 6v6a4 4 0 0 0 4 4h4M8 6a2 2 0 1 0 0-.01M18 16a2 2 0 1 0 0 .01M8 12v9",
  alert: "M12 9v4M12 17h.01M10.3 3.9 1.8 18a2 2 0 0 0 1.7 3h17a2 2 0 0 0 1.7-3L13.7 3.9a2 2 0 0 0-3.4 0z",
  cog: "M12 15a3 3 0 1 0 0-6 3 3 0 0 0 0 6zM19.4 15a1.7 1.7 0 0 0 .3 1.8l.1.1a2 2 0 1 1-2.8 2.8l-.1-.1a1.7 1.7 0 0 0-2.8 1.2V21a2 2 0 1 1-4 0v-.1a1.7 1.7 0 0 0-2.8-1.2l-.1.1a2 2 0 1 1-2.8-2.8l.1-.1a1.7 1.7 0 0 0-1.2-2.8H3a2 2 0 1 1 0-4h.1a1.7 1.7 0 0 0 1.2-2.8l-.1-.1a2 2 0 1 1 2.8-2.8l.1.1a1.7 1.7 0 0 0 2.8-1.2V3a2 2 0 1 1 4 0v.1a1.7 1.7 0 0 0 2.8 1.2l.1-.1a2 2 0 1 1 2.8 2.8l-.1.1a1.7 1.7 0 0 0 1.2 2.8H21a2 2 0 1 1 0 4h-.1a1.7 1.7 0 0 0-1.5 1.1z",
} as const;

export function Icon({ name, className = "h-4 w-4" }: { name: keyof typeof ICONS; className?: string }) {
  return (
    <svg viewBox="0 0 24 24" fill="none" stroke="currentColor" strokeWidth={1.8} strokeLinecap="round"
         strokeLinejoin="round" className={className} aria-hidden="true">
      <path d={ICONS[name]} />
    </svg>
  );
}

function NavItem({ item, active }: { item: Item; active: boolean }) {
  const base = "flex items-center gap-3 rounded-md px-3 py-2 text-sm";
  if (item.soon) {
    return (
      <span className={`${base} cursor-default text-slate-400`} title="coming in a later phase">
        <Icon name={item.icon} /> {item.label}
        <span className="ml-auto rounded bg-slate-100 px-1.5 text-[10px] uppercase tracking-wide text-slate-400">soon</span>
      </span>
    );
  }
  return (
    <Link href={item.href} aria-current={active ? "page" : undefined}
          className={`${base} relative ${active ? "bg-slate-100 font-medium text-slate-900" : "text-slate-600 hover:bg-slate-50 hover:text-slate-900"}`}>
      {active && <span className="absolute inset-y-1.5 left-0 w-1 rounded-r bg-yellow-400" aria-hidden="true" />}
      <Icon name={item.icon} className={`h-4 w-4 ${active ? "text-slate-900" : "text-slate-500"}`} /> {item.label}
    </Link>
  );
}

export default function Sidebar({ email, admin }: { email: string; admin: boolean }) {
  const path = usePathname() ?? "";
  const isActive = (href: string) => path === href || path.startsWith(href + "/");
  return (
    <aside className="fixed inset-y-0 left-0 z-40 flex w-60 flex-col border-r border-slate-200 bg-white text-slate-700">
      <Link href="/home" className="flex items-center gap-2 px-5 py-5">
        <span className="flex h-8 w-8 items-center justify-center rounded-lg bg-yellow-400 text-sm font-extrabold text-navy">B</span>
        <span>
          <span className="block text-sm font-semibold text-slate-900">BusinessEnrich</span>
          <span className="block text-[11px] text-slate-500">local business data</span>
        </span>
      </Link>
      <nav className="flex-1 space-y-6 overflow-y-auto px-3 pb-4">
        <div>
          <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">Workspace</div>
          <div className="space-y-0.5">{WORKSPACE.map((i) => <NavItem key={i.href} item={i} active={isActive(i.href)} />)}</div>
        </div>
        {admin && (
          <div>
            <div className="px-3 pb-1 text-[11px] font-semibold uppercase tracking-wider text-slate-400">Admin</div>
            <div className="space-y-0.5">{ADMIN.map((i) => <NavItem key={i.href} item={i} active={isActive(i.href)} />)}</div>
          </div>
        )}
      </nav>
      <form action={signOut} className="border-t border-slate-200 px-4 py-3">
        <Link href="/account" className="block truncate text-xs text-slate-500 hover:text-slate-900" title={`${email} · my account`}>{email}</Link>
        <button className="mt-1 text-xs text-slate-600 hover:text-slate-900">Sign out →</button>
      </form>
    </aside>
  );
}
