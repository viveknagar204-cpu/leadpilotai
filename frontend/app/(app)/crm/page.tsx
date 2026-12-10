"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { STAGES, label } from "@/lib/types";
import { fmtDate, fmtNum } from "@/lib/utils";
import { ScoreBadge } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/table";
import { ErrorNote, Select } from "@/components/ui/form";
import { Tabs } from "@/components/ui/tabs";

type Col = { stage: string; count: number; truncated: boolean; open_deal_value: { currency: string; deals: number; value: number }[]; leads: { id: string; name: string; score: number | null; band: string | null; industry: string | null }[] };
type Task = { id: string; title: string; status: string; due_at: string | null; overdue: boolean; lead_id: string | null };
type Deal = { id: string; lead_id: string; title: string; value: number; currency: string; probability: number; status: string; expected_revenue: number };
const TABS = ["Pipeline", "My tasks", "Deals"] as const;

export default function CrmPage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Pipeline");
  return (<><PageHeader title="CRM" subtitle="Move leads through the pipeline, track follow-ups and deal value." />
    <Tabs tabs={TABS} value={tab} onChange={setTab} />{tab === "Pipeline" && <Pipeline />}{tab === "My tasks" && <Tasks />}{tab === "Deals" && <Deals />}</>);
}

function Pipeline() {
  const { me } = useAuth();
  const canEdit = !!me && me.role !== "viewer";
  const [cols, setCols] = useState<Col[] | null>(null);
  const [mine, setMine] = useState(false);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<{ stages: Col[] }>(`/crm/pipeline${mine && me ? `?owner_id=${me.id}` : ""}`).then((r) => setCols(r.stages)).catch((e) => setErr(e.message)); }, [mine, me]);
  useEffect(load, [load]);
  async function move(id: string, stage: string) { try { await api(`/leads/${id}`, { method: "PATCH", json: { stage } }); load(); } catch (e: any) { setErr(e.message); } }
  if (!cols) return <p className="text-sm text-muted">Loading</p>;
  return (
    <>
      <label className="mb-3 flex items-center gap-2 text-sm"><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} />Only leads I own</label>
      <ErrorNote>{err}</ErrorNote>
      <div className="flex gap-3 overflow-x-auto pb-4">
        {cols.map((c) => (
          <section key={c.stage} className="w-64 shrink-0 rounded-lg bg-surface ring-1 ring-line" aria-label={label(c.stage)}>
            <header className="border-b border-line px-3 py-2.5"><div className="flex justify-between text-sm font-semibold"><span>{label(c.stage)}</span><span className="tabular-nums text-muted">{fmtNum(c.count)}</span></div>
              {c.open_deal_value.map((d) => <div key={d.currency} className="text-xs text-muted">{d.deals} open deal{d.deals === 1 ? "" : "s"}, {d.currency} {fmtNum(d.value)}</div>)}</header>
            <ul className="max-h-[60vh] space-y-2 overflow-y-auto p-2">
              {c.leads.map((l) => (
                <li key={l.id} className="rounded border border-line p-2.5 text-sm">
                  <Link href={`/leads/${l.id}`} className="font-medium hover:text-lagoon-ink hover:underline">{l.name}</Link>
                  <div className="mt-1 flex items-center justify-between text-xs text-muted"><span className="truncate">{l.industry ?? ""}</span><ScoreBadge score={l.score} band={l.band} /></div>
                  {canEdit && <Select aria-label={`Move ${l.name}`} className="mt-2 h-8 text-xs" value={c.stage} onChange={(e) => move(l.id, e.target.value)}>{STAGES.map((s) => <option key={s} value={s}>{label(s)}</option>)}</Select>}
                </li>))}
              {c.leads.length === 0 && <li className="px-2 py-4 text-center text-xs text-muted">Empty</li>}
              {c.truncated && <li className="px-2 py-1 text-center text-xs text-muted">Showing the first 50</li>}
            </ul>
          </section>))}
      </div>
    </>
  );
}

function Tasks() {
  const [tasks, setTasks] = useState<Task[]>([]);
  const [notif, setNotif] = useState<{ unread: number; items: { id: string; title: string; link: string | null; read: boolean }[] }>({ unread: 0, items: [] });
  const load = useCallback(() => { api<Task[]>("/crm/tasks?mine=true&status=open").then(setTasks); api("/notifications").then(setNotif as any); }, []);
  useEffect(load, [load]);
  return (
    <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
      <DataTable heads={["Task", "Due", ""]} empty={tasks.length === 0 ? "You have no open tasks." : undefined} min={420}>
        {tasks.map((t) => (<tr key={t.id}><td className="px-4 py-3">{t.lead_id ? <Link href={`/leads/${t.lead_id}`} className="hover:underline">{t.title}</Link> : t.title}</td>
          <td className={`px-4 py-3 ${t.overdue ? "text-rose" : "text-muted"}`}>{t.due_at ? `${t.overdue ? "Overdue " : ""}${fmtDate(t.due_at)}` : "No date"}</td>
          <td className="px-4 py-3 text-right"><Button size="sm" variant="secondary" onClick={async () => { await api(`/crm/tasks/${t.id}`, { method: "PATCH" }); load(); }}>Done</Button></td></tr>))}
      </DataTable>
      <section className="rounded-lg bg-surface p-5 ring-1 ring-line"><div className="mb-3 flex justify-between"><h2 className="font-semibold">Notifications</h2>
        {notif.unread > 0 && <Button size="sm" variant="ghost" onClick={async () => { await api("/notifications/read", { method: "POST" }); load(); }}>Mark all read</Button>}</div>
        <ul className="space-y-2 text-sm">{notif.items.map((n) => <li key={n.id} className={n.read ? "text-muted" : "font-medium"}>{n.link ? <Link href={n.link} className="hover:underline">{n.title}</Link> : n.title}</li>)}
          {notif.items.length === 0 && <li className="text-muted">Nothing new.</li>}</ul></section>
    </div>
  );
}

function Deals() {
  const [deals, setDeals] = useState<Deal[] | null>(null);
  useEffect(() => { api<Deal[]>("/crm/deals").then(setDeals).catch(() => setDeals([])); }, []);
  return (
    <DataTable heads={["Deal", "Status", "Value", "Probability", "Expected"]} empty={deals && deals.length === 0 ? "No deals yet. Add one from a lead's CRM tab." : undefined} min={640}>
      {deals?.map((d) => (<tr key={d.id}><td className="px-4 py-3"><Link href={`/leads/${d.lead_id}`} className="font-medium hover:underline">{d.title}</Link></td><td className="px-4 py-3">{label(d.status)}</td>
        <td className="px-4 py-3 tabular-nums">{d.currency} {fmtNum(d.value)}</td><td className="px-4 py-3 tabular-nums">{d.probability}%</td><td className="px-4 py-3 tabular-nums">{d.currency} {fmtNum(d.expected_revenue)}</td></tr>))}
    </DataTable>
  );
}
