"use client";
import { Suspense, useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { useSearchParams } from "next/navigation";
import { OctagonAlert } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { label } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, DataTable } from "@/components/ui/table";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";
import { Tabs } from "@/components/ui/tabs";
import { cn } from "@/lib/utils";

const TABS = ["Campaigns", "Templates", "Settings"] as const;
type Settings = { paused: boolean; sender_name: string | null; postal_address: string | null; hourly_limit: number; daily_limit: number };
type Msg = { id: string; lead_id: string; business_name: string; channel: string; recipient: string | null; subject: string | null; body: string; status: string; block_reason: string | null; error: string | null; reply_sentiment: string | null };
const TONE: Record<string, string> = { draft: "bg-canvas text-muted", approved: "bg-lagoon-soft text-lagoon-ink", sent: "bg-lagoon-soft text-lagoon-ink", delivered: "bg-lagoon-soft text-lagoon-ink", read: "bg-lagoon-soft text-lagoon-ink",
  replied: "bg-lagoon-soft text-lagoon-ink", blocked: "bg-rose-soft text-rose", failed: "bg-rose-soft text-rose", manual_pending: "bg-amber-soft text-amber" };

function Inner() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Campaigns");
  const [settings, setSettings] = useState<Settings | null>(null);
  const { me } = useAuth();
  const isAdmin = !!me && ["owner", "admin"].includes(me.role);
  const loadSettings = useCallback(() => { api<Settings>("/outreach/settings").then(setSettings).catch(() => {}); }, []);
  useEffect(loadSettings, [loadSettings]);
  return (
    <>
      <PageHeader title="Outreach" subtitle="Every send re-checks consent, suppression, country rules, sender identity and limits. Blocked means nothing was sent."
        actions={settings && isAdmin && !settings.paused ? <EmergencyStop onDone={loadSettings} /> : undefined} />
      {settings?.paused && (
        <div role="alert" className="mb-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-rose/40 bg-rose-soft px-4 py-3 text-sm text-rose">
          <span className="flex items-center gap-2 font-medium"><OctagonAlert size={18} />Emergency stop is active. Nothing can be sent.</span>
          {isAdmin && <Button variant="secondary" size="sm" onClick={async () => { await api("/outreach/resume", { method: "POST" }); loadSettings(); }}>Resume outreach</Button>}
        </div>)}
      <Tabs tabs={TABS} value={tab} onChange={setTab} />
      {tab === "Campaigns" && <Campaigns />}{tab === "Templates" && <Templates />}{tab === "Settings" && <SettingsTab s={settings} reload={loadSettings} isAdmin={isAdmin} />}
    </>
  );
}
export default function OutreachPage() { return <Suspense fallback={<p className="text-sm text-muted">Loading</p>}><Inner /></Suspense>; }

function EmergencyStop({ onDone }: { onDone: () => void }) {
  const [sure, setSure] = useState(false);
  if (!sure) return <Button variant="danger" onClick={() => setSure(true)}>Emergency stop</Button>;
  return <div className="flex items-center gap-2 text-sm"><span>Pause all outreach now?</span>
    <Button variant="danger" size="sm" onClick={async () => { await api("/outreach/emergency-stop", { method: "POST" }); setSure(false); onDone(); }}>Stop everything</Button>
    <Button variant="ghost" size="sm" onClick={() => setSure(false)}>Cancel</Button></div>;
}

function Campaigns() {
  const params = useSearchParams();
  const [open, setOpen] = useState<string | null>(params.get("campaign"));
  const [list, setList] = useState<any[]>([]);
  const load = useCallback(() => { api<any[]>("/outreach/campaigns").then(setList); }, []);
  useEffect(load, [load]);
  if (open) return <CampaignDetail id={open} onBack={() => { setOpen(null); load(); }} />;
  return (
    <DataTable heads={["Campaign", "Channel", "Status", "Messages", ""]} empty={list.length === 0 ? "No outreach campaigns yet. Open a lead, go to its Outreach tab and save a draft." : undefined} min={620}>
      {list.map((c) => (<tr key={c.id}><td className="px-4 py-3 font-medium">{c.name}</td><td className="px-4 py-3">{label(c.channel)}</td><td className="px-4 py-3">{label(c.status)}</td>
        <td className="px-4 py-3 text-xs text-muted">{Object.entries(c.counts).map(([k, v]) => `${v} ${k}`).join(", ") || "None"}</td>
        <td className="px-4 py-3 text-right"><Button size="sm" variant="secondary" onClick={() => setOpen(c.id)}>Open</Button></td></tr>))}
    </DataTable>
  );
}

function CampaignDetail({ id, onBack }: { id: string; onBack: () => void }) {
  const { me } = useAuth();
  const canSend = !!me && ["owner", "admin", "manager"].includes(me.role);
  const [c, setC] = useState<{ name: string; status: string; channel: string; messages: Msg[] } | null>(null);
  const [edit, setEdit] = useState<Record<string, { subject: string; body: string }>>({});
  const [err, setErr] = useState(""); const [note, setNote] = useState("");
  const load = useCallback(() => { api<any>(`/outreach/campaigns/${id}`).then(setC).catch((e) => setErr(e.message)); }, [id]);
  useEffect(load, [load]);
  const run = (fn: () => Promise<any>) => async () => { setErr(""); setNote(""); try { const r = await fn(); if (r?.summary) setNote("Result: " + Object.entries(r.summary).map(([k, v]) => `${v} ${k}`).join(", ")); load(); } catch (e: any) { setErr(e.message); } };
  if (!c) return err ? <ErrorNote>{err}</ErrorNote> : <p className="text-sm text-muted">Loading</p>;
  const approved = c.messages.filter((m) => m.status === "approved").length;
  return (
    <>
      <button onClick={onBack} className="mb-3 text-sm text-muted hover:text-ink">Back to campaigns</button>
      <div className="mb-4 flex flex-wrap items-center justify-between gap-3">
        <h2 className="text-lg font-semibold">{c.name} <span className="ml-2 text-sm font-normal text-muted">{label(c.status)}</span></h2>
        <div className="flex flex-wrap gap-2">
          {canSend && <Button disabled={approved === 0} onClick={run(() => api("/outreach/send", { method: "POST", json: { campaign_id: id } }))}>Send {approved} approved</Button>}
          {canSend && c.status !== "paused" && <Button variant="secondary" onClick={run(() => api(`/outreach/campaigns/${id}/pause`, { method: "POST" }))}>Pause</Button>}
          {canSend && c.status === "paused" && <Button variant="secondary" onClick={run(() => api(`/outreach/campaigns/${id}/resume`, { method: "POST" }))}>Resume</Button>}
          {canSend && c.status !== "stopped" && <Button variant="danger" onClick={run(() => api(`/outreach/campaigns/${id}/stop`, { method: "POST" }))}>Stop</Button>}
        </div>
      </div>
      <ErrorNote>{err}</ErrorNote>{note && <p role="status" className="mb-3 text-sm text-lagoon-ink">{note}</p>}
      <div className="space-y-3">
        {c.messages.map((m) => {
          const ed = edit[m.id];
          return (
            <article key={m.id} className="rounded-lg bg-surface p-4 ring-1 ring-line">
              <div className="flex flex-wrap items-center justify-between gap-2 text-sm">
                <div><Link href={`/leads/${m.lead_id}`} className="font-medium hover:underline">{m.business_name}</Link><span className="ml-2 text-muted">{m.recipient ? `${label(m.channel)} to ${m.recipient}` : `No ${m.channel} contact on record`}</span></div>
                <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", TONE[m.status])}>{label(m.status)}{m.reply_sentiment ? `, ${m.reply_sentiment} reply` : ""}</span>
              </div>
              {(m.block_reason || m.error) && <p className="mt-2 rounded bg-rose-soft px-3 py-2 text-sm text-rose">{m.block_reason ?? m.error}</p>}
              {ed ? (
                <div className="mt-3 space-y-2">
                  {m.channel !== "linkedin" && <Input value={ed.subject} onChange={(e) => setEdit({ ...edit, [m.id]: { ...ed, subject: e.target.value } })} aria-label="Subject" />}
                  <textarea value={ed.body} rows={9} onChange={(e) => setEdit({ ...edit, [m.id]: { ...ed, body: e.target.value } })} className="w-full rounded border border-line p-3 text-sm" aria-label="Message" />
                  <div className="flex gap-2"><Button size="sm" onClick={run(async () => { await api(`/outreach/messages/${m.id}`, { method: "PATCH", json: { subject: ed.subject || null, body: ed.body } }); setEdit({ ...edit, [m.id]: undefined as any }); })}>Save edits</Button>
                    <Button size="sm" variant="ghost" onClick={() => setEdit({ ...edit, [m.id]: undefined as any })}>Cancel</Button></div>
                </div>
              ) : (
                <div className="mt-3 text-sm">{m.subject && <p className="font-medium">{m.subject}</p>}<p className="mt-1 whitespace-pre-wrap text-muted">{m.body}</p></div>)}
              {!ed && ["draft", "approved", "blocked", "failed"].includes(m.status) && (
                <div className="mt-3 flex flex-wrap gap-2">
                  <Button size="sm" variant="secondary" onClick={() => setEdit({ ...edit, [m.id]: { subject: m.subject ?? "", body: m.body } })}>Edit</Button>
                  {m.status !== "approved" && <Button size="sm" onClick={run(() => api(`/outreach/messages/${m.id}/approve`, { method: "POST" }))}>Approve</Button>}
                  {m.channel === "linkedin" && <Button size="sm" variant="secondary" onClick={run(() => api(`/outreach/messages/${m.id}/mark-sent`, { method: "POST" }))}>I sent this on LinkedIn</Button>}
                </div>)}
            </article>);
        })}
      </div>
    </>
  );
}

function Templates() {
  const [d, setD] = useState<{ templates: any[]; kinds: string[]; languages: string[] } | null>(null);
  const [f, setF] = useState({ name: "", kind: "email_short_intro", channel: "email", language: "en", subject: "", body: "", wa: "" });
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<any>("/outreach/templates").then(setD); }, []);
  useEffect(load, [load]);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setErr("");
    try { await api("/outreach/templates", { method: "POST", json: { name: f.name, kind: f.kind, channel: f.channel, language: f.language, subject: f.subject || null, body: f.body, whatsapp_template_name: f.wa || null } }); setF({ ...f, name: "", body: "", subject: "", wa: "" }); load(); } catch (e: any) { setErr(e.message); }
  }
  return (
    <div className="grid gap-6 lg:grid-cols-[1fr_1.2fr]">
      <form onSubmit={add} className="space-y-3 rounded-lg bg-surface p-5 ring-1 ring-line">
        <h2 className="font-semibold">New template</h2>
        <Field label="Name"><Input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} /></Field>
        <div className="grid grid-cols-3 gap-2">
          <Field label="Type"><Select value={f.kind} onChange={(e) => setF({ ...f, kind: e.target.value })}>{d?.kinds.map((k) => <option key={k} value={k}>{label(k)}</option>)}</Select></Field>
          <Field label="Channel"><Select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}><option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="linkedin">LinkedIn</option></Select></Field>
          <Field label="Language"><Select value={f.language} onChange={(e) => setF({ ...f, language: e.target.value })}>{d?.languages.map((l) => <option key={l} value={l}>{l}</option>)}</Select></Field>
        </div>
        <Field label="Subject"><Input value={f.subject} onChange={(e) => setF({ ...f, subject: e.target.value })} /></Field>
        <Field label="Body" hint="Placeholders: {name} {obs} {service} {sender} {company}. {obs} is always filled from verified observations."><textarea required rows={7} value={f.body} onChange={(e) => setF({ ...f, body: e.target.value })} className="w-full rounded border border-line p-2 text-sm" /></Field>
        {f.channel === "whatsapp" && <Field label="Meta-approved template name" hint="Required for business-initiated WhatsApp messages."><Input value={f.wa} onChange={(e) => setF({ ...f, wa: e.target.value })} /></Field>}
        <ErrorNote>{err}</ErrorNote><Button type="submit">Save template</Button>
      </form>
      <DataTable heads={["Template", "Type", "Channel", "Language", ""]} empty={d && d.templates.length === 0 ? "No custom templates. Built-in wording is used by default." : undefined} min={520}>
        {d?.templates.map((t) => (<tr key={t.id}><td className="px-4 py-3 font-medium">{t.name}</td><td className="px-4 py-3">{label(t.kind)}</td><td className="px-4 py-3">{label(t.channel)}</td><td className="px-4 py-3">{t.language}</td>
          <td className="px-4 py-3 text-right"><Button size="sm" variant="ghost" onClick={async () => { await api(`/outreach/templates/${t.id}`, { method: "DELETE" }); load(); }}>Delete</Button></td></tr>))}
      </DataTable>
    </div>
  );
}

function SettingsTab({ s, reload, isAdmin }: { s: Settings | null; reload: () => void; isAdmin: boolean }) {
  const [f, setF] = useState({ sender_name: "", postal_address: "", hourly_limit: "20", daily_limit: "100" });
  const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  useEffect(() => { if (s) setF({ sender_name: s.sender_name ?? "", postal_address: s.postal_address ?? "", hourly_limit: String(s.hourly_limit), daily_limit: String(s.daily_limit) }); }, [s]);
  async function save(e: React.FormEvent) {
    e.preventDefault(); setErr(""); setMsg("");
    try { await api("/outreach/settings", { method: "PUT", json: { sender_name: f.sender_name, postal_address: f.postal_address, hourly_limit: Number(f.hourly_limit), daily_limit: Number(f.daily_limit) } }); setMsg("Saved."); reload(); } catch (e: any) { setErr(e.message); }
  }
  return (
    <Card title="Sender identity and limits">
      <p className="mb-4 max-w-xl text-sm text-muted">Marketing email must identify the sender and include a postal address. These are added to every email together with a one-click unsubscribe link. Email is blocked until they are set.</p>
      <form onSubmit={save} className="grid max-w-xl gap-3">
        <Field label="Sender name"><Input disabled={!isAdmin} value={f.sender_name} onChange={(e) => setF({ ...f, sender_name: e.target.value })} /></Field>
        <Field label="Postal address"><Input disabled={!isAdmin} value={f.postal_address} onChange={(e) => setF({ ...f, postal_address: e.target.value })} /></Field>
        <div className="grid grid-cols-2 gap-3"><Field label="Max per hour"><Input type="number" min={1} disabled={!isAdmin} value={f.hourly_limit} onChange={(e) => setF({ ...f, hourly_limit: e.target.value })} /></Field>
          <Field label="Max per day"><Input type="number" min={1} disabled={!isAdmin} value={f.daily_limit} onChange={(e) => setF({ ...f, daily_limit: e.target.value })} /></Field></div>
        <ErrorNote>{err}</ErrorNote>{msg && <p role="status" className="text-sm text-lagoon-ink">{msg}</p>}
        {isAdmin ? <Button type="submit" className="w-fit">Save</Button> : <p className="text-sm text-muted">Only admins can change these.</p>}
      </form>
    </Card>
  );
}
