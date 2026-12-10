"use client";
import Link from "next/link";
import { useState } from "react";
import { api } from "@/lib/api";
import { SERVICES, label } from "@/lib/types";
import { Card } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";

const EMAIL_KINDS = ["email_professional", "email_short_intro", "follow_up", "proposal_website", "proposal_automation", "proposal_chatbot", "proposal_crm", "proposal_mobile_app"];
const LI_KINDS = ["linkedin_connect", "linkedin_follow_up"];
const LANGS: Record<string, string> = { en: "English", hi: "Hindi", fr: "French", es: "Spanish" };
type Preview = { subject: string | null; body: string; warnings: string[]; evidence_used: { key: string; text: string }[]; note: string };

export function OutreachPanel({ leadId, leadName, canEdit }: { leadId: string; leadName: string; canEdit: boolean }) {
  const [f, setF] = useState({ channel: "email", kind: "email_short_intro", language: "en", tone: "formal", service: "" });
  const [pv, setPv] = useState<Preview | null>(null);
  const [subject, setSubject] = useState("");
  const [body, setBody] = useState("");
  const [error, setError] = useState("");
  const [created, setCreated] = useState<string | null>(null);
  const kinds = f.channel === "linkedin" ? LI_KINDS : EMAIL_KINDS;
  const set = (k: string) => (e: React.ChangeEvent<HTMLSelectElement>) => {
    const v = e.target.value;
    setF((p) => ({ ...p, [k]: v, ...(k === "channel" ? { kind: v === "linkedin" ? "linkedin_connect" : "email_short_intro" } : {}) })); setPv(null);
  };

  async function preview() {
    setError(""); setCreated(null);
    try { const r = await api<Preview>("/outreach/preview", { method: "POST", json: { lead_id: leadId, kind: f.kind, language: f.language, tone: f.tone, service: f.service || null } });
      setPv(r); setSubject(r.subject ?? ""); setBody(r.body); } catch (e: any) { setError(e.message); setPv(null); }
  }
  async function createDraft() {
    setError("");
    try {
      const c = await api<any>("/outreach/campaigns", { method: "POST", json: { name: `${leadName}: ${label(f.kind)}`, channel: f.channel, kind: f.kind, language: f.language, tone: f.tone, service: f.service || null, lead_ids: [leadId] } });
      const m = c.messages[0];
      if (!m) throw new Error(c.skipped?.[0]?.reason ?? "No message was created.");
      if (body !== pv?.body || subject !== (pv?.subject ?? "")) await api(`/outreach/messages/${m.id}`, { method: "PATCH", json: { body, subject: subject || null } });
      setCreated(c.id);
    } catch (e: any) { setError(e.message); }
  }
  if (!canEdit) return <p className="text-sm text-muted">Your role cannot create outreach.</p>;

  return (
    <div className="max-w-3xl space-y-4">
      <Card title="Compose from evidence">
        <p className="mb-4 text-sm text-muted">Messages are built only from what was observed about this business, and you review and edit everything before anything is sent. Sending is a separate, consent-checked step under Outreach.</p>
        <div className="grid gap-3 sm:grid-cols-3">
          <Field label="Channel"><Select value={f.channel} onChange={set("channel")}><option value="email">Email</option><option value="whatsapp">WhatsApp</option><option value="linkedin">LinkedIn (manual)</option></Select></Field>
          <Field label="Message type"><Select value={f.kind} onChange={set("kind")}>{kinds.map((k) => <option key={k} value={k}>{label(k)}</option>)}</Select></Field>
          <Field label="Language"><Select value={f.language} onChange={set("language")}>{Object.entries(LANGS).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
          <Field label="Tone"><Select value={f.tone} onChange={set("tone")}><option value="formal">Formal</option><option value="friendly">Friendly</option></Select></Field>
          <Field label="About service" hint="Optional"><Select value={f.service} onChange={set("service")}><option value="">Best-evidenced</option>{Object.entries(SERVICES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></Field>
        </div>
        <Button className="mt-4" onClick={preview}>Generate preview</Button>
      </Card>
      <ErrorNote>{error}</ErrorNote>
      {pv && (
        <Card title="Review and edit">
          {f.channel !== "linkedin" && <Field label="Subject"><Input value={subject} onChange={(e) => setSubject(e.target.value)} /></Field>}
          <div className="mt-3"><Field label="Message"><textarea value={body} onChange={(e) => setBody(e.target.value)} rows={12} className="w-full rounded border border-line bg-surface p-3 text-sm leading-relaxed" /></Field></div>
          <ul className="mt-3 space-y-1 text-xs text-muted">{pv.warnings.map((w) => <li key={w}>Note: {w}</li>)}<li>Based on: {pv.evidence_used.map((e) => e.text).join("; ")}</li><li>{pv.note}</li></ul>
          <div className="mt-4 flex items-center gap-3">
            <Button onClick={createDraft}>Save as draft</Button>
            {created && <Link className="text-sm text-lagoon-ink underline" href={`/outreach?campaign=${created}`}>Draft saved. Review it under Outreach.</Link>}
          </div>
        </Card>)}
    </div>
  );
}
