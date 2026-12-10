"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { SERVICES, label } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { Card } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";

type Act = { id: string; kind: string; summary: string; occurred_at: string };
type Task = { id: string; title: string; status: string; due_at: string | null; overdue: boolean };
type Deal = { id: string; title: string; service: string | null; value: number; currency: string; probability: number; status: string; expected_revenue: number };

export function CrmPanel({ leadId, canEdit, onChange }: { leadId: string; canEdit: boolean; onChange: () => void }) {
  const [acts, setActs] = useState<Act[]>([]);
  const [tasks, setTasks] = useState<Task[]>([]);
  const [deals, setDeals] = useState<Deal[]>([]);
  const [error, setError] = useState("");
  const [note, setNote] = useState({ kind: "note", summary: "" });
  const [task, setTask] = useState({ title: "", due: "" });
  const [deal, setDeal] = useState({ title: "", service: "", value: "", probability: "20" });

  const load = useCallback(() => {
    Promise.all([api(`/crm/activities?lead_id=${leadId}`), api(`/crm/tasks?lead_id=${leadId}`), api(`/crm/deals?lead_id=${leadId}`)])
      .then(([a, t, d]) => { setActs(a); setTasks(t); setDeals(d); }).catch((e) => setError(e.message));
  }, [leadId]);
  useEffect(load, [load]);

  const act = (fn: () => Promise<unknown>) => async (e?: React.FormEvent) => { e?.preventDefault(); setError(""); try { await fn(); load(); onChange(); } catch (err: any) { setError(err.message); } };

  return (
    <div className="grid gap-6 lg:grid-cols-2">
      <ErrorNote>{error}</ErrorNote>
      <div className="space-y-6">
        <Card title="Deals">
          {deals.length === 0 && <p className="text-sm text-muted">No deals yet.</p>}
          <ul className="space-y-3">{deals.map((d) => (
            <li key={d.id} className="rounded border border-line p-3 text-sm">
              <div className="flex justify-between"><b>{d.title}</b><span className="text-muted">{label(d.status)}</span></div>
              <div className="text-muted">{d.currency} {d.value.toLocaleString()} · {d.probability}% · expected {d.currency} {d.expected_revenue.toLocaleString()}{d.service ? ` · ${SERVICES[d.service] ?? d.service}` : ""}</div>
              {canEdit && d.status === "open" && (<div className="mt-2 flex gap-2">
                <Button size="sm" onClick={act(() => api(`/crm/deals/${d.id}`, { method: "PATCH", json: { status: "won" } }))}>Mark won</Button>
                <Button size="sm" variant="secondary" onClick={act(() => api(`/crm/deals/${d.id}`, { method: "PATCH", json: { status: "lost" } }))}>Mark lost</Button></div>)}
            </li>))}</ul>
          {canEdit && (
            <form onSubmit={act(async () => { await api("/crm/deals", { method: "POST", json: { lead_id: leadId, title: deal.title, service: deal.service || null, value: Number(deal.value || 0), probability: Number(deal.probability) } }); setDeal({ title: "", service: "", value: "", probability: "20" }); })}
              className="mt-4 grid gap-2 border-t border-line pt-4 sm:grid-cols-2">
              <Field label="Deal title"><Input required value={deal.title} onChange={(e) => setDeal({ ...deal, title: e.target.value })} /></Field>
              <Field label="Service"><Select value={deal.service} onChange={(e) => setDeal({ ...deal, service: e.target.value })}><option value="">Not set</option>{Object.entries(SERVICES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
              <Field label="Value" hint="In the lead's country currency."><Input type="number" min={0} value={deal.value} onChange={(e) => setDeal({ ...deal, value: e.target.value })} /></Field>
              <Field label="Win probability %" hint="Set by you; never estimated."><Input type="number" min={0} max={100} value={deal.probability} onChange={(e) => setDeal({ ...deal, probability: e.target.value })} /></Field>
              <div className="sm:col-span-2"><Button type="submit">Add deal</Button></div>
            </form>)}
        </Card>
        <Card title="Tasks and reminders">
          <ul className="space-y-2 text-sm">{tasks.map((t) => (
            <li key={t.id} className="flex items-center justify-between gap-3">
              <span className={t.status === "done" ? "text-muted line-through" : ""}>{t.title}{t.due_at && <span className={`ml-2 text-xs ${t.overdue ? "text-rose" : "text-muted"}`}>{t.overdue ? "Overdue " : "Due "}{fmtDate(t.due_at)}</span>}</span>
              {canEdit && <Button size="sm" variant="ghost" onClick={act(() => api(`/crm/tasks/${t.id}?done=${t.status !== "done"}`, { method: "PATCH" }))}>{t.status === "done" ? "Reopen" : "Done"}</Button>}
            </li>))}{tasks.length === 0 && <li className="text-muted">No tasks.</li>}</ul>
          {canEdit && (
            <form onSubmit={act(async () => { await api("/crm/tasks", { method: "POST", json: { title: task.title, lead_id: leadId, due_at: task.due ? new Date(task.due).toISOString() : null } }); setTask({ title: "", due: "" }); })}
              className="mt-4 flex flex-wrap items-end gap-2 border-t border-line pt-4">
              <div className="min-w-[180px] flex-1"><Field label="New task"><Input required value={task.title} onChange={(e) => setTask({ ...task, title: e.target.value })} /></Field></div>
              <Field label="Due"><Input type="date" value={task.due} onChange={(e) => setTask({ ...task, due: e.target.value })} /></Field>
              <Button type="submit">Add</Button>
            </form>)}
        </Card>
      </div>
      <Card title="Activity">
        {canEdit && (
          <form onSubmit={act(async () => { await api("/crm/activities", { method: "POST", json: { lead_id: leadId, ...note } }); setNote({ ...note, summary: "" }); })} className="mb-4 space-y-2">
            <div className="flex gap-2"><Select value={note.kind} onChange={(e) => setNote({ ...note, kind: e.target.value })} className="w-36">{["note", "call", "email", "meeting", "proposal"].map((k) => <option key={k} value={k}>{label(k)}</option>)}</Select>
              <Input required placeholder="What happened?" value={note.summary} onChange={(e) => setNote({ ...note, summary: e.target.value })} /></div>
            <Button type="submit" size="sm">Log activity</Button>
          </form>)}
        <ul className="space-y-3 text-sm">{acts.map((a) => (
          <li key={a.id} className="border-l-2 border-line pl-3"><div className="text-xs text-muted">{label(a.kind)} · {fmtDate(a.occurred_at)}</div>{a.summary}</li>))}
          {acts.length === 0 && <li className="text-muted">No activity yet.</li>}</ul>
      </Card>
    </div>
  );
}
