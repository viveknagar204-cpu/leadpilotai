"use client";
import Link from "next/link";
import { useCallback, useEffect, useState } from "react";
import { api, qs } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { BAND_LABEL, SERVICES, label, type Lead, type Page } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { ScoreBadge } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, DataTable } from "@/components/ui/table";
import { ErrorNote, Select } from "@/components/ui/form";
import { Tabs } from "@/components/ui/tabs";

type Audit = { id: string; lead_id: string; business_name: string; url: string; status: string; https: boolean | null; response_ms: number | null; gaps: string[]; created_at: string; error: string | null };
const TABS = ["Ranked leads", "Website audits", "Scoring weights"] as const;
const WEIGHT_NAMES: Record<string, string> = { business_fit: "Business fit", website_opportunity: "Website opportunity", automation_opportunity: "Automation opportunity",
  ai_crm_opportunity: "AI and CRM opportunity", contact_quality: "Contact data quality", activity_freshness: "Activity and freshness", purchasing_potential: "Purchasing potential" };
const GAP: Record<string, string> = { mobile_viewport: "Not mobile-ready", https: "No HTTPS", online_booking: "No online booking", chat_widget: "No chat", crm_tracking: "No CRM tooling" };

export default function IntelligencePage() {
  const [tab, setTab] = useState<(typeof TABS)[number]>("Ranked leads");
  return (<><PageHeader title="AI intelligence" subtitle="Every recommendation lists the evidence behind it. Unreviewed items stay unknown." />
    <Tabs tabs={TABS} value={tab} onChange={setTab} />
    {tab === "Ranked leads" && <Ranked />}{tab === "Website audits" && <Audits />}{tab === "Scoring weights" && <Weights />}</>);
}

function Ranked() {
  const { me } = useAuth();
  const canRun = !!me && ["owner", "admin", "manager"].includes(me.role);
  const [f, setF] = useState({ band: "", service: "" });
  const [data, setData] = useState<Page<Lead> | null>(null);
  const [err, setErr] = useState("");
  const [note, setNote] = useState("");
  const load = useCallback(() => { api<Page<Lead>>(`/leads${qs({ ...f, sort: "score", order: "desc", page_size: 50 })}`).then(setData).catch((e) => setErr(e.message)); }, [f]);
  useEffect(load, [load]);
  async function analyzeUnscored() {
    setErr(""); setNote("");
    try {
      const all = await api<Page<Lead>>(`/leads${qs({ stage: "discovered", page_size: 100 })}`);
      const ids = all.items.map((l) => l.id).slice(0, 25);
      if (!ids.length) { setNote("Every lead has already been analysed."); return; }
      await api("/leads/analyze-bulk", { method: "POST", json: { lead_ids: ids } }); setNote(`Analysed ${ids.length} leads.`); load();
    } catch (e: any) { setErr(e.message); }
  }
  return (
    <>
      <div className="mb-4 flex flex-wrap items-center gap-2">
        <div className="w-44"><Select aria-label="Band" value={f.band} onChange={(e) => setF({ ...f, band: e.target.value })}><option value="">Band: any</option>{Object.entries(BAND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></div>
        <div className="w-56"><Select aria-label="Service" value={f.service} onChange={(e) => setF({ ...f, service: e.target.value })}><option value="">Service: any</option>{Object.entries(SERVICES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select></div>
        {canRun && <Button variant="secondary" onClick={analyzeUnscored}>Analyse up to 25 new leads</Button>}
      </div>
      <ErrorNote>{err}</ErrorNote>{note && <p role="status" className="mb-3 text-sm text-lagoon-ink">{note}</p>}
      <DataTable heads={["Business", "Industry", "Score", "Verification", "Stage"]} empty={data && data.items.length === 0 ? "No analysed leads match. Open a lead and run an analysis." : undefined} min={640}>
        {data?.items.filter((l) => l.lead_score !== null || !f.band).map((l) => (
          <tr key={l.id}><td className="px-4 py-3"><Link className="font-medium hover:text-lagoon-ink hover:underline" href={`/leads/${l.id}`}>{l.name}</Link></td>
            <td className="px-4 py-3">{l.industry ?? "Unknown"}</td><td className="px-4 py-3"><ScoreBadge score={l.lead_score} band={l.score_band} /></td>
            <td className="px-4 py-3">{label(l.verification_status)}</td><td className="px-4 py-3">{label(l.stage)}</td></tr>))}
      </DataTable>
    </>
  );
}

function Audits() {
  const [rows, setRows] = useState<Audit[] | null>(null);
  useEffect(() => { api<Audit[]>("/website-audits").then(setRows).catch(() => setRows([])); }, []);
  return (
    <DataTable heads={["Business", "Website", "Result", "Speed", "Gaps seen", "Reviewed"]} empty={rows && rows.length === 0 ? "No websites have been reviewed yet." : undefined} min={820}>
      {rows?.map((a) => (
        <tr key={a.id}><td className="px-4 py-3"><Link className="font-medium hover:underline" href={`/leads/${a.lead_id}`}>{a.business_name}</Link></td>
          <td className="max-w-[220px] truncate px-4 py-3 text-muted" title={a.url}>{a.url}</td>
          <td className="px-4 py-3"><span className={a.status === "ok" ? "text-lagoon-ink" : "text-amber"}>{label(a.status)}</span>{a.error && <div className="text-xs text-muted">{a.error}</div>}</td>
          <td className="px-4 py-3 tabular-nums">{a.response_ms ? `${a.response_ms} ms` : "n/a"}</td>
          <td className="px-4 py-3 text-xs">{a.gaps.length ? a.gaps.map((g) => GAP[g]).join(", ") : <span className="text-muted">None seen</span>}</td>
          <td className="px-4 py-3 text-muted">{fmtDate(a.created_at)}</td></tr>))}
    </DataTable>
  );
}

function Weights() {
  const { me } = useAuth();
  const isAdmin = !!me && ["owner", "admin"].includes(me.role);
  const [w, setW] = useState<Record<string, number>>({});
  const [targets, setTargets] = useState("");
  const [msg, setMsg] = useState(""); const [err, setErr] = useState("");
  useEffect(() => { api<any>("/scoring/config").then((c) => { setW(c.weights); setTargets(c.target_industries.join(", ")); }).catch((e) => setErr(e.message)); }, []);
  const total = Object.values(w).reduce((a, b) => a + (Number(b) || 0), 0);
  async function save() {
    setErr(""); setMsg("");
    try { await api("/scoring/config", { method: "PUT", json: { weights: w, target_industries: targets.split(",").map((t) => t.trim()).filter(Boolean) } }); setMsg("Saved. Re-run analysis on a lead to apply the new weights."); } catch (e: any) { setErr(e.message); }
  }
  return (
    <Card title="Score weights">
      <p className="mb-4 text-sm text-muted">Weights must add up to 100. Bands: Hot 80 to 100, Warm 60 to 79, Cold 40 to 59, Low priority 0 to 39.</p>
      <div className="grid max-w-xl gap-3">{Object.entries(w).map(([k, v]) => (
        <label key={k} className="flex items-center justify-between gap-4 text-sm"><span>{WEIGHT_NAMES[k] ?? k}</span>
          <input type="number" min={0} max={100} disabled={!isAdmin} value={v} onChange={(e) => setW({ ...w, [k]: Number(e.target.value) })} className="h-9 w-24 rounded border border-line px-2 text-right tabular-nums" /></label>))}</div>
      <p className={`mt-3 text-sm ${total === 100 ? "text-muted" : "text-rose"}`}>Total: {total} / 100</p>
      <div className="mt-4 max-w-xl"><label className="mb-1 block text-[13px] font-medium" htmlFor="targets">Target industries (comma separated keywords)</label>
        <textarea id="targets" disabled={!isAdmin} value={targets} onChange={(e) => setTargets(e.target.value)} rows={3} className="w-full rounded border border-line p-2 text-sm" /></div>
      <ErrorNote>{err}</ErrorNote>{msg && <p role="status" className="mt-3 text-sm text-lagoon-ink">{msg}</p>}
      {isAdmin ? <Button className="mt-4" onClick={save} disabled={total !== 100}>Save weights</Button> : <p className="mt-4 text-sm text-muted">Only admins can change weights.</p>}
    </Card>
  );
}
