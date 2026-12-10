"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { useParams, useRouter } from "next/navigation";
import { ArrowLeft } from "lucide-react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { COUNTRY_NAMES, STAGES, label, type LeadDetail } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { StatusBadge } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { ErrorNote, Select } from "@/components/ui/form";
import { Tabs } from "@/components/ui/tabs";
import { CrmPanel } from "@/components/lead/crm";
import { IntelligencePanel } from "@/components/lead/intelligence";
import { OutreachPanel } from "@/components/lead/outreach";
import { ScoreBadge } from "@/components/badges";

export default function LeadPage() {
  const { id } = useParams<{ id: string }>();
  const router = useRouter();
  const { me } = useAuth();
  const [lead, setLead] = useState<LeadDetail | null>(null);
  const [error, setError] = useState("");
  const [confirming, setConfirming] = useState(false);
  const [tab, setTab] = useState<"Details" | "Intelligence" | "CRM" | "Outreach">("Details");
  const canEdit = !!me && me.role !== "viewer";
  const canDelete = !!me && ["owner", "admin", "manager"].includes(me.role);

  const load = useCallback(() => { api<LeadDetail>(`/leads/${id}`).then(setLead).catch((e) => setError(e.message)); }, [id]);
  useEffect(load, [load]);

  async function setStage(stage: string) {
    setError("");
    try { setLead(await api<LeadDetail>(`/leads/${id}`, { method: "PATCH", json: { stage } })); } catch (e: any) { setError(e.message); }
  }
  async function remove() {
    try { await api(`/leads/${id}`, { method: "DELETE" }); router.replace("/leads"); } catch (e: any) { setError(e.message); }
  }

  if (error && !lead) return <><BackLink /><ErrorNote>{error}</ErrorNote></>;
  if (!lead) return <p className="text-sm text-muted">Loading</p>;
  const loc = lead.locations[0];

  return (
    <>
      <BackLink />
      <PageHeader title={lead.name} subtitle={lead.industry ?? "No industry recorded"}
        actions={canDelete ? (confirming
          ? <div className="flex items-center gap-2 text-sm"><span>Delete this lead?</span><Button variant="danger" size="sm" onClick={remove}>Delete</Button><Button variant="ghost" size="sm" onClick={() => setConfirming(false)}>Cancel</Button></div>
          : <Button variant="danger" size="sm" onClick={() => setConfirming(true)}>Delete lead</Button>) : undefined} />
      <ErrorNote>{error}</ErrorNote>
      <div className="mb-4"><ScoreBadge score={lead.lead_score} band={lead.score_band} /></div>
      <Tabs tabs={["Details", "Intelligence", "CRM", "Outreach"] as const} value={tab} onChange={setTab} />
      {tab === "Intelligence" && <IntelligencePanel leadId={id} canAnalyze={canEdit} onAnalyzed={load} />}
      {tab === "CRM" && <CrmPanel leadId={id} canEdit={canEdit} onChange={load} />}
      {tab === "Outreach" && <OutreachPanel leadId={id} leadName={lead.name} canEdit={canEdit} />}
      {tab === "Details" && <div className="grid gap-6 lg:grid-cols-[1.4fr_1fr]">
        <div className="space-y-6">
          <Card title="Business">
            <Row k="Verification"><StatusBadge value={lead.verification_status} /></Row>
            <Row k="Website">{lead.website ? <a className="text-lagoon-ink hover:underline" href={lead.website} target="_blank" rel="noopener noreferrer">{lead.website}</a> : "None listed"}
              <span className="ml-2 text-xs text-muted">Reachability: {label(lead.website_status)}</span></Row>
            <Row k="Address">{loc ? [loc.address_line, loc.city, loc.state, loc.postal_code, COUNTRY_NAMES[loc.country_code] ?? loc.country_code].filter(Boolean).join(", ") : "Not given"}</Row>
            {lead.description && <Row k="Description">{lead.description}</Row>}
            {Object.keys(lead.social_profiles).length > 0 && <Row k="Social">{Object.entries(lead.social_profiles).map(([k, v]) => <a key={k} href={v} target="_blank" rel="noopener noreferrer" className="mr-3 text-lagoon-ink hover:underline">{label(k)}</a>)}</Row>}
          </Card>
          <Card title="Public contact details">
            {lead.contacts.length === 0 ? <p className="text-sm text-muted">No phone or email on record.</p> : lead.contacts.map((c) => (
              <Row key={c.id} k={label(c.kind)}>{c.value} <span className="ml-2 text-xs text-muted">{label(c.verification_status)}</span></Row>))}
            <p className="mt-3 text-xs leading-relaxed text-muted">These are public business details. They are not consent to send marketing messages; check eligibility under Compliance.</p>
          </Card>
        </div>
        <div className="space-y-6">
          <Card title="Pipeline">
            <label className="mb-1 block text-[13px] font-medium" htmlFor="stage">Stage</label>
            <Select id="stage" value={lead.stage} disabled={!canEdit} onChange={(e) => setStage(e.target.value)}>
              {STAGES.map((s) => <option key={s} value={s}>{label(s)}</option>)}</Select>
            <p className="mt-2 text-xs text-muted">Changes are recorded in the audit log.</p>
          </Card>
          <Card title={`Sources (${lead.sources.length})`}>
            <ul className="space-y-3 text-sm">
              {lead.sources.map((s) => (
                <li key={s.id}><div className="font-medium">{label(s.source_type)}: {s.source_name}</div>
                  <div className="text-xs text-muted">Collected {fmtDate(s.collected_at)}, {label(s.reliability)}</div>
                  {s.source_url && <a href={s.source_url} target="_blank" rel="noopener noreferrer" className="text-xs text-lagoon-ink hover:underline">{s.source_url}</a>}</li>))}
            </ul>
          </Card>
        </div>
      </div>}
    </>
  );
}

const BackLink = () => <Link href="/leads" className="mb-3 inline-flex items-center gap-1.5 text-sm text-muted hover:text-ink"><ArrowLeft size={15} />Find leads</Link>;
const Card = ({ title, children }: { title: string; children: React.ReactNode }) => <section className="rounded-lg bg-surface p-5 ring-1 ring-line"><h2 className="mb-3 font-semibold">{title}</h2>{children}</section>;
const Row = ({ k, children }: { k: string; children: React.ReactNode }) => <div className="grid grid-cols-[110px_1fr] gap-3 border-b border-line/60 py-2 text-sm last:border-0"><dt className="text-muted">{k}</dt><dd className="min-w-0 break-words">{children}</dd></div>;
