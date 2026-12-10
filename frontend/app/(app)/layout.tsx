"use client";
import Link from "next/link";
import { usePathname, useRouter } from "next/navigation";
import { BarChart3, Compass, KanbanSquare, LayoutDashboard, LogOut, Plug, Search, Send, ShieldCheck, Sparkles, Users } from "lucide-react";
import { useAuth, useRequireAuth } from "@/lib/auth";
import { cn } from "@/lib/utils";

const NAV = [
  { href: "/", label: "Overview", icon: LayoutDashboard, roles: null },
  { href: "/leads", label: "Find leads", icon: Search, roles: null },
  { href: "/discovery", label: "Discovery", icon: Compass, roles: null },
  { href: "/intelligence", label: "AI intelligence", icon: Sparkles, roles: null },
  { href: "/crm", label: "CRM", icon: KanbanSquare, roles: null },
  { href: "/outreach", label: "Outreach", icon: Send, roles: null },
  { href: "/analytics", label: "Analytics", icon: BarChart3, roles: null },
  { href: "/compliance", label: "Compliance", icon: ShieldCheck, roles: null },
  { href: "/integrations", label: "Integrations", icon: Plug, roles: ["owner", "admin"] },
  { href: "/team", label: "Team", icon: Users, roles: ["owner", "admin"] },
];

export default function AppLayout({ children }: { children: React.ReactNode }) {
  const { me, loading } = useRequireAuth();
  const { signOut } = useAuth();
  const path = usePathname();
  const router = useRouter();
  if (loading || !me) return <div className="grid min-h-screen place-items-center text-sm text-muted">Loading</div>;
  const items = NAV.filter((n) => !n.roles || n.roles.includes(me.role));
  const active = (h: string) => (h === "/" ? path === "/" : path.startsWith(h));

  return (
    <div className="min-h-screen md:grid md:grid-cols-[232px_1fr]">
      <aside className="bg-harbor text-harbor-text md:sticky md:top-0 md:flex md:h-screen md:flex-col">
        <div className="px-5 py-4 text-lg font-semibold tracking-tight text-white">LeadPilot AI</div>
        <nav className="flex gap-1 overflow-x-auto px-3 pb-3 md:flex-1 md:flex-col md:overflow-visible" aria-label="Main">
          {items.map(({ href, label, icon: Icon }) => (
            <Link key={href} href={href} aria-current={active(href) ? "page" : undefined}
              className={cn("flex items-center gap-2.5 whitespace-nowrap rounded px-3 py-2 text-sm hover:bg-harbor-soft hover:text-white",
                active(href) && "bg-harbor-soft font-medium text-white")}>
              <Icon size={17} />{label}
            </Link>
          ))}
        </nav>
        <div className="hidden border-t border-harbor-soft p-4 md:block">
          <div className="truncate text-sm font-medium text-white">{me.full_name}</div>
          <div className="truncate text-xs">{me.organization_name} · {me.role}</div>
          <button onClick={async () => { await signOut(); router.replace("/login"); }}
            className="mt-3 flex items-center gap-2 text-sm hover:text-white"><LogOut size={15} />Sign out</button>
        </div>
      </aside>
      <main className="min-w-0 p-5 md:p-8">{children}</main>
    </div>
  );
}
