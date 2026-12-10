"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { label, type Page } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";
import { cn } from "@/lib/utils";

const CHANNELS = ["email", "whatsapp", "sms", "phone", "linkedin"];
type Supp = { id: string; channel: string; value: string; reason: string; created_at: string };
type Consent = { id: string; channel: string; value: string; status: string; basis: string; evidence: Record<string, string>; granted_at: string; expires_at: string | null };
const TABS = ["Check eligibility", "Suppression list", "Consent records", "Countries", "Privacy"] as const;

export default function CompliancePage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Check eligibility");
  return (
    <>
      <PageHeader title="Compliance" subtitle="A contact is only eligible when consent is recorded with evidence and the recipient is not suppressed." />
      <div role="tablist" className="mb-5 flex gap-1 border-b border-line">
        {TABS.map((t) => (
          <button key={t} role="tab" aria-selected={tab === t} onClick={() => setTab(t)}
            className={cn("-mb-px border-b-2 px-4 py-2 text-sm", tab === t ? "border-lagoon font-medium text-ink" : "border-transparent text-muted hover:text-ink")}>{t}</button>))}
      </div>
      {tab === "Check eligibility" && <Check />}
      {tab === "Suppression list" && <Suppression />}
      {tab === "Consent records" && <Consents />}
      {tab === "Countries" && <Countries />}
      {tab === "Privacy" && <Privacy />}
    </>
  );
}

function Check() {
  const [channel, setChannel] = useState("email");
  const [value, setValue] = useState("");
  const [res, setRes] = useState<{ eligible: boolean; reasons: string[] } | null>(null);
  const [error, setError] = useState("");
  async function run(e: React.FormEvent) {
    e.preventDefault(); setError(""); setRes(null);
    try { setRes(await api("/compliance/check", { method: "POST", json: { channel, value } })); } catch (err: any) { setError(err.message); }
  }
  return (
    <form onSubmit={run} className="max-w-lg space-y-4 rounded-lg bg-surface p-5 ring-1 ring-line">
      <Field label="Channel"><Select value={channel} onChange={(e) => setChannel(e.target.value)}>{CHANNELS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select></Field>
      <Field label="Recipient" hint="Email address, or phone number in international format such as +919876543210."><Input required value={value} onChange={(e) => setValue(e.target.value)} /></Field>
      <Button type="submit">Check eligibility</Button>
      <ErrorNote>{error}</ErrorNote>
      {res && (
        <div role="status" className={cn("rounded border px-3 py-2 text-sm", res.eligible ? "border-lagoon/30 bg-lagoon-soft text-lagoon-ink" : "border-amber/30 bg-amber-soft text-amber")}>
          {res.eligible ? "Eligible: valid consent with evidence is on file and the recipient is not suppressed." : <>Not eligible. {res.reasons.join(" ")}</>}
        </div>)}
    </form>
  );
}

function usePaged<T>(path: string) {
  const [d, setD] = useState<Page<T> | null>(null);
  const [error, setError] = useState("");
  const load = useCallback(() => { api<Page<T>>(path).then(setD).catch((e) => setError(e.message)); }, [path]);
  useEffect(load, [load]);
  return { d, error, load, setError };
}

function Table({ heads, children, empty }: { heads: string[]; children: React.ReactNode; empty?: string }) {
  return (
    <div className="overflow-x-auto rounded-lg bg-surface ring-1 ring-line">
      <table className="w-full min-w-[640px] text-left text-sm">
        <thead className="border-b border-line text-[13px] text-muted"><tr>{heads.map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
        <tbody className="divide-y divide-line/70">{children}</tbody>
      </table>
      {empty && <p className="px-6 py-10 text-center text-sm text-muted">{empty}</p>}
    </div>
  );
}

function Suppression() {
  const { me } = useAuth();
  const { d, error, load, setError } = usePaged<Supp>("/suppression?page_size=100");
  const [f, setF] = useState({ channel: "email", value: "", reason: "opt_out" });
  const canWrite = !!me && me.role !== "viewer";
  const isAdmin = !!me && ["owner", "admin"].includes(me.role);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try { await api("/suppression", { method: "POST", json: f }); setF({ ...f, value: "" }); load(); } catch (err: any) { setError(err.message); }
  }
  async function remove(id: string) { try { await api(`/suppression/${id}`, { method: "DELETE" }); load(); } catch (err: any) { setError(err.message); } }
  return (
    <div className="space-y-4">
      {canWrite && (
        <form onSubmit={add} className="grid gap-3 rounded-lg bg-surface p-5 ring-1 ring-line sm:grid-cols-[150px_1fr_150px_auto] sm:items-end">
          <Field label="Channel"><Select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}><option value="all">All channels</option>{CHANNELS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select></Field>
          <Field label="Address" hint="Use @example.com to block a whole domain."><Input required value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></Field>
          <Field label="Reason"><Select value={f.reason} onChange={(e) => setF({ ...f, reason: e.target.value })}>{["opt_out", "complaint", "bounce", "legal", "manual"].map((r) => <option key={r} value={r}>{label(r)}</option>)}</Select></Field>
          <Button type="submit">Suppress</Button>
        </form>)}
      <ErrorNote>{error}</ErrorNote>
      <Table heads={["Address", "Channel", "Reason", "Added", ""]} empty={d && d.items.length === 0 ? "Nobody is suppressed yet." : undefined}>
        {d?.items.map((s) => (
          <tr key={s.id}><td className="px-4 py-3 font-medium">{s.value}</td><td className="px-4 py-3">{s.channel === "all" ? "All channels" : label(s.channel)}</td>
            <td className="px-4 py-3">{label(s.reason)}</td><td className="px-4 py-3 text-muted">{fmtDate(s.created_at)}</td>
            <td className="px-4 py-3 text-right">{isAdmin && <Button variant="ghost" size="sm" onClick={() => remove(s.id)}>Remove</Button>}</td></tr>))}
      </Table>
    </div>
  );
}

function Consents() {
  const { me } = useAuth();
  const { d, error, load, setError } = usePaged<Consent>("/consents?page_size=100");
  const [f, setF] = useState({ channel: "email", value: "", status: "granted", basis: "express", source: "", expires: "" });
  const canWrite = !!me && ["owner", "admin", "manager"].includes(me.role);
  async function add(e: React.FormEvent) {
    e.preventDefault(); setError("");
    const body = { channel: f.channel, value: f.value, status: f.status, basis: f.basis,
      evidence: f.source ? { source: f.source } : {}, expires_at: f.expires ? new Date(f.expires).toISOString() : null };
    try { await api("/consents", { method: "POST", json: body }); setF({ ...f, value: "", source: "" }); load(); } catch (err: any) { setError(err.message); }
  }
  return (
    <div className="space-y-4">
      {canWrite ? (
        <form onSubmit={add} className="grid gap-3 rounded-lg bg-surface p-5 ring-1 ring-line sm:grid-cols-2 lg:grid-cols-3">
          <Field label="Channel"><Select value={f.channel} onChange={(e) => setF({ ...f, channel: e.target.value })}>{CHANNELS.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select></Field>
          <Field label="Recipient"><Input required value={f.value} onChange={(e) => setF({ ...f, value: e.target.value })} /></Field>
          <Field label="Record"><Select value={f.status} onChange={(e) => setF({ ...f, status: e.target.value })}><option value="granted">Consent granted</option><option value="withdrawn">Consent withdrawn</option></Select></Field>
          <Field label="Basis"><Select value={f.basis} onChange={(e) => setF({ ...f, basis: e.target.value })}>{["express", "implied_existing_relationship", "inquiry", "conspicuous_publication", "other"].map((b) => <option key={b} value={b}>{label(b)}</option>)}</Select></Field>
          <Field label="Evidence" hint={f.status === "granted" ? "Required. Form URL, email reference or signed document ID." : "Optional for withdrawals."}>
            <Input required={f.status === "granted"} value={f.source} onChange={(e) => setF({ ...f, source: e.target.value })} /></Field>
          <Field label="Expires on" hint="Leave empty if it does not expire."><Input type="date" value={f.expires} onChange={(e) => setF({ ...f, expires: e.target.value })} /></Field>
          <div className="sm:col-span-2 lg:col-span-3"><Button type="submit">Record</Button></div>
        </form>) : <p className="text-sm text-muted">Managers and above can record consent.</p>}
      <ErrorNote>{error}</ErrorNote>
      <Table heads={["Recipient", "Channel", "Status", "Basis", "Evidence", "Recorded"]} empty={d && d.items.length === 0 ? "No consent records yet." : undefined}>
        {d?.items.map((c) => (
          <tr key={c.id}><td className="px-4 py-3 font-medium">{c.value}</td><td className="px-4 py-3">{label(c.channel)}</td>
            <td className="px-4 py-3">{label(c.status)}</td><td className="px-4 py-3">{label(c.basis)}</td>
            <td className="max-w-[240px] truncate px-4 py-3 text-muted" title={c.evidence?.source}>{c.evidence?.source ?? "None"}</td>
            <td className="px-4 py-3 text-muted">{fmtDate(c.granted_at)}</td></tr>))}
      </Table>
    </div>
  );
}

type CRule = { requires_consent: boolean; overridable: boolean; automated: boolean; notes: string[] };
type CState = { code: string; name: string; activated: boolean; reviewer_name: string | null; overrides: Record<string, any>; rules: Record<string, CRule>; disclaimer: string };

function Countries() {
  const { me } = useAuth();
  const isOwner = me?.role === "owner";
  const [list, setList] = useState<CState[]>([]);
  const [err, setErr] = useState("");
  const load = useCallback(() => { api<CState[]>("/compliance/countries").then(setList).catch((e) => setErr(e.message)); }, []);
  useEffect(load, [load]);
  return (
    <div className="space-y-5">
      <p className="max-w-3xl text-sm text-muted">Each country starts inactive. These rules are conservative starting points, not legal advice. An owner activates a country only after a named person has reviewed them; outreach to inactive countries is blocked.</p>
      <ErrorNote>{err}</ErrorNote>
      {list.map((c) => <CountryCard key={c.code} c={c} isOwner={isOwner} reload={load} />)}
    </div>
  );
}

function CountryCard({ c, isOwner, reload }: { c: CState; isOwner: boolean; reload: () => void }) {
  const [f, setF] = useState({ reviewer: "", note: "", confirm: false, relax: false });
  const [err, setErr] = useState("");
  async function activate(e: React.FormEvent) {
    e.preventDefault(); setErr("");
    try {
      await api(`/compliance/countries/${c.code}/activate`, { method: "POST", json: { reviewer_name: f.reviewer, review_note: f.note, confirm_legal_review: f.confirm, overrides: f.relax ? { email: { requires_consent: false } } : {} } });
      reload();
    } catch (e: any) { setErr(e.message); }
  }
  return (
    <section className="rounded-lg bg-surface p-5 ring-1 ring-line">
      <div className="mb-3 flex items-center justify-between"><h2 className="font-semibold">{c.name}</h2>
        <span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", c.activated ? "bg-lagoon-soft text-lagoon-ink" : "bg-amber-soft text-amber")}>{c.activated ? `Active, reviewed by ${c.reviewer_name}` : "Not activated"}</span></div>
      <div className="grid gap-4 md:grid-cols-2">
        {Object.entries(c.rules).map(([ch, r]) => (
          <div key={ch} className="text-sm"><div className="font-medium">{label(ch)} <span className="font-normal text-muted">{r.automated ? "sent by the platform" : "manual only"}, {r.requires_consent ? "consent required" : "consent not required"}{c.overrides?.[ch] ? " (relaxed by owner)" : ""}</span></div>
            <ul className="mt-1 list-disc space-y-0.5 pl-5 text-xs text-muted">{r.notes.map((n, i) => <li key={i}>{n}</li>)}</ul></div>))}
      </div>
      {isOwner && (
        <form onSubmit={activate} className="mt-4 grid gap-3 border-t border-line pt-4 md:grid-cols-2">
          <Field label="Reviewed by"><Input required value={f.reviewer} onChange={(e) => setF({ ...f, reviewer: e.target.value })} /></Field>
          <Field label="Review note" hint="At least 10 characters."><Input required minLength={10} value={f.note} onChange={(e) => setF({ ...f, note: e.target.value })} /></Field>
          {c.code === "US" && <label className="flex items-start gap-2 text-sm md:col-span-2"><input type="checkbox" className="mt-1" checked={f.relax} onChange={(e) => setF({ ...f, relax: e.target.checked })} />Counsel has approved relaxing the consent requirement for business email (CAN-SPAM opt-out model). Suppression and unsubscribe still apply. Text, WhatsApp and calls can never be relaxed.</label>}
          <label className="flex items-start gap-2 text-sm md:col-span-2"><input type="checkbox" required className="mt-1" checked={f.confirm} onChange={(e) => setF({ ...f, confirm: e.target.checked })} />I confirm these rules have been reviewed for legal suitability.</label>
          <ErrorNote>{err}</ErrorNote>
          <div className="flex gap-2 md:col-span-2"><Button type="submit">{c.activated ? "Update review" : "Activate country"}</Button>
            {c.activated && <Button type="button" variant="danger" onClick={async () => { await api(`/compliance/countries/${c.code}/activate`, { method: "DELETE" }); reload(); }}>Deactivate</Button>}</div>
        </form>)}
      {!isOwner && !c.activated && <p className="mt-3 text-sm text-muted">Only the owner can activate a country.</p>}
    </section>
  );
}

function Privacy() {
  const { me } = useAuth();
  const [v, setV] = useState(""); const [keep, setKeep] = useState(true); const [res, setRes] = useState<any>(null); const [err, setErr] = useState("");
  if (!me || !["owner", "admin"].includes(me.role)) return <p className="text-sm text-muted">Only owners and admins can process erasure requests.</p>;
  async function erase(e: React.FormEvent) { e.preventDefault(); setErr(""); setRes(null); try { setRes(await api("/privacy/erase", { method: "POST", json: { value: v, keep_suppression: keep } })); setV(""); } catch (e: any) { setErr(e.message); } }
  return (
    <form onSubmit={erase} className="max-w-lg space-y-4 rounded-lg bg-surface p-5 ring-1 ring-line">
      <h2 className="font-semibold">Erase a person's contact data</h2>
      <p className="text-sm text-muted">Deletes the stored email or phone, consent records and conversation content, and redacts sent message text. This cannot be undone.</p>
      <Field label="Email address or phone number"><Input required value={v} onChange={(e) => setV(e.target.value)} /></Field>
      <label className="flex items-start gap-2 text-sm"><input type="checkbox" className="mt-1" checked={keep} onChange={(e) => setKeep(e.target.checked)} />Keep the address on the suppression list so this person is never contacted again (recommended).</label>
      <ErrorNote>{err}</ErrorNote>
      <Button type="submit" variant="danger">Erase</Button>
      {res && <p role="status" className="text-sm text-lagoon-ink">Done: {Object.entries(res).map(([k, n]) => `${n} ${k.replace(/_/g, " ")}`).join(", ")}.</p>}
    </form>
  );
}
