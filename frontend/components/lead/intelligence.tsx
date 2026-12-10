"use client";
import { useCallback, useEffect, useState } from "react";
import { Sparkles } from "lucide-react";
import { api } from "@/lib/api";
import { BAND_LABEL, label, type Audit, type Rec, type ScoreResp } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { ScoreBadge } from "@/components/badges";
import { Card } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "@/components/ui/form";

const COMPONENT_NAMES: Record<string, string> = {
  business_fit: "Business fit", website_opportunity: "Website opportunity", automation_opportunity: "Automation opportunity",
  ai_crm_opportunity: "AI and CRM opportunity", contact_quality: "Contact data quality", activity_freshness: "Activity and freshness",
  purchasing_potential: "Purchasing potential",
};
const KIND: Record<string, { text: string; cls: string }> = {
  detected: { text: "Seen", cls: "bg-lagoon-soft text-lagoon-ink" },
  not_detected: { text: "Not seen on pages reviewed", cls: "bg-amber-soft text-amber" },
  context: { text: "Industry assumption", cls: "bg-canvas text-muted" },
  unknown: { text: "Unknown", cls: "bg-canvas text-muted" },
};

export function IntelligencePanel({ leadId, canAnalyze, onAnalyzed }: { leadId: string; canAnalyze: boolean; onAnalyzed: () => void }) {
  const [recs, setRecs] = useState<{ analyzed: boolean; recommendations: Rec[]; unknowns: { key: string; text: string }[] } | null>(null);
  const [score, setScore] = useState<ScoreResp | null>(null);
  const [audit, setAudit] = useState<Audit | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");

  const load = useCallback(async () => {
    try {
      const [r, s, a] = await Promise.all([api(`/leads/${leadId}/recommendations`), api(`/leads/${leadId}/score`), api(`/leads/${leadId}/audit`)]);
      setRecs(r); setScore(s); setAudit(a);
    } catch (e: any) { setError(e.message); }
  }, [leadId]);
  useEffect(() => { load(); }, [load]);

  async function run() {
    setBusy(true); setError("");
    try { await api(`/leads/${leadId}/analyze`, { method: "POST" }); await load(); onAnalyzed(); } catch (e: any) { setError(e.message); }
    setBusy(false);
  }
  if (!recs) return error ? <ErrorNote>{error}</ErrorNote> : <p className="text-sm text-muted">Loading</p>;

  return (
    <div className="space-y-6">
      <ErrorNote>{error}</ErrorNote>
      {canAnalyze && (
        <div className="flex flex-wrap items-center gap-3">
          <Button onClick={run} disabled={busy}><Sparkles size={16} />{busy ? "Analysing" : recs.analyzed ? "Re-run analysis" : "Analyse this lead"}</Button>
          <span className="text-sm text-muted">Reviews the homepage (respecting robots.txt), then scores the lead. Nothing is guessed.</span>
        </div>
      )}
      {!recs.analyzed ? (
        <p className="rounded-lg border border-dashed border-line bg-surface p-6 text-sm text-muted">This lead has not been analysed yet, so there are no recommendations or score.</p>
      ) : (<>
        {score?.scored && score.breakdown && (
          <Card title="Lead score" actions={<ScoreBadge score={score.total ?? null} band={score.band ?? null} />}>
            <p className="mb-4 text-sm text-muted">
              Sales opportunity score {score.total}/100 ({BAND_LABEL[score.band ?? ""]}). Verification confidence is a separate measure:{" "}
              <b className="text-ink">{score.verification_confidence}/100</b>.
            </p>
            <ul className="space-y-3">
              {Object.entries(score.breakdown).map(([k, c]) => (
                <li key={k}>
                  <div className="flex items-baseline justify-between text-sm"><span className="font-medium">{COMPONENT_NAMES[k] ?? label(k)}</span>
                    <span className="tabular-nums text-muted">{c.score} / {c.max}</span></div>
                  <div className="mt-1 h-1.5 rounded-full bg-canvas"><div className="h-1.5 rounded-full bg-lagoon" style={{ width: `${c.max ? (c.score / c.max) * 100 : 0}%` }} /></div>
                  <p className="mt-1 text-xs text-muted">{c.unknown && "No evidence yet. "}{c.reasons.join(" ")}</p>
                </li>))}
            </ul>
          </Card>)}

        <Card title={`Recommended services (${recs.recommendations.length})`}>
          {recs.recommendations.length === 0 && <p className="text-sm text-muted">No service has enough evidence behind it. We only recommend what the evidence supports.</p>}
          <div className="space-y-4">
            {recs.recommendations.map((r) => (
              <article key={r.id} className="rounded-lg border border-line p-4">
                <div className="flex flex-wrap items-center justify-between gap-2">
                  <h3 className="font-semibold">{r.service_label}</h3>
                  <span className="text-xs text-muted">Confidence {Math.round(r.confidence * 100)}% ({r.confidence_label})</span>
                </div>
                <p className="mt-1 text-sm">{r.summary}</p>
                <ul className="mt-3 space-y-1.5 text-sm">
                  {r.evidence.map((e, i) => (
                    <li key={i} className="flex gap-2"><span className={`mt-0.5 h-fit shrink-0 rounded px-1.5 py-0.5 text-[11px] font-medium ${KIND[e.kind]?.cls}`}>{KIND[e.kind]?.text}</span><span>{e.text}</span></li>))}
                </ul>
                {r.questions.length > 0 && <p className="mt-3 text-sm"><b>Questions to confirm:</b> {r.questions.join(" ")}</p>}
                {r.pitch && <p className="mt-2 text-sm text-muted"><b className="text-ink">Suggested angle:</b> {r.pitch}</p>}
                {r.next_action && <p className="mt-2 text-sm"><b>Next action:</b> {r.next_action}</p>}
              </article>))}
          </div>
        </Card>

        {audit && (
          <Card title="Website review">
            <p className="text-sm">{audit.url} <span className="text-muted">· {label(audit.status)}{audit.response_ms ? `, ${audit.response_ms} ms` : ""}</span></p>
            {audit.error && <p className="mt-1 text-sm text-amber">{audit.error}</p>}
            <ul className="mt-3 grid gap-x-6 gap-y-1.5 text-sm md:grid-cols-2">
              {Object.entries(audit.findings).map(([k, f]) => (
                <li key={k} className="flex gap-2"><span className={f.status === "detected" ? "text-lagoon-ink" : "text-amber"}>{f.status === "detected" ? "●" : "○"}</span><span>{f.evidence}</span></li>))}
            </ul>
            {audit.technologies.length > 0 && <p className="mt-3 text-sm text-muted">Detected: {audit.technologies.map((t) => t.name).join(", ")}</p>}
            <p className="mt-3 text-xs text-muted">{audit.note}</p>
          </Card>)}

        {recs.unknowns.length > 0 && (
          <Card title="Not yet known"><ul className="space-y-1 text-sm text-muted">{[...new Set(recs.unknowns.map((u) => u.text))].map((t) => <li key={t}>{t}</li>)}</ul></Card>)}
      </>)}
    </div>
  );
}
