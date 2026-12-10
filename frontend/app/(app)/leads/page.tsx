"use client";
import Link from "next/link";
import { Suspense, useCallback, useEffect, useState } from "react";
import { useRouter, useSearchParams } from "next/navigation";
import { Upload } from "lucide-react";
import { api, qs } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { BAND_LABEL, COUNTRY_NAMES, SERVICES, STAGES, label, type Lead, type Page } from "@/lib/types";
import { fmtDate, fmtNum } from "@/lib/utils";
import { ScoreBadge, StatusBadge } from "@/components/badges";
import { ImportDialog } from "@/components/import-dialog";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { ErrorNote, Input, Select } from "@/components/ui/form";

type Facets = { countries: string[]; states: string[]; cities: string[]; industries: string[]; sources: string[]; verification_statuses: string[] };
const EMPTY = { q: "", country: "", state: "", city: "", industry: "", verification_status: "", stage: "", has_website: "", has_phone: "", has_email: "", source_type: "", band: "", service: "", min_score: "" };

function LeadsInner() {
  const params = useSearchParams();
  const router = useRouter();
  const { me } = useAuth();
  const canImport = !!me && ["owner", "admin", "manager"].includes(me.role);
  const [f, setF] = useState(EMPTY);
  const [q, setQ] = useState("");
  const [page, setPage] = useState(1);
  const [data, setData] = useState<Page<Lead> | null>(null);
  const [facets, setFacets] = useState<Facets | null>(null);
  const [error, setError] = useState("");
  const [selected, setSelected] = useState<string[]>([]);
  const [note, setNote] = useState("");
  const [importing, setImporting] = useState(params.get("import") === "1" && canImport);

  useEffect(() => { const t = setTimeout(() => { setF((p) => ({ ...p, q })); setPage(1); }, 300); return () => clearTimeout(t); }, [q]);
  const loadFacets = useCallback(() => { api<Facets>("/leads/facets").then(setFacets).catch(() => {}); }, []);
  useEffect(loadFacets, [loadFacets]);

  const load = useCallback(() => {
    setError("");
    api<Page<Lead>>(`/leads${qs({ ...f, page, page_size: 25 })}`).then(setData).catch((e) => setError(e.message));
  }, [f, page]);
  useEffect(load, [load]);

  const setFilter = (k: keyof typeof EMPTY) => (e: React.ChangeEvent<HTMLSelectElement>) => { setF({ ...f, [k]: e.target.value }); setPage(1); };
  const active = Object.entries(f).some(([k, v]) => k !== "q" && v) || f.q;
  async function analyzeSelected() {
    setNote(""); setError("");
    try { const r = await api<{ submitted: number }>("/leads/analyze-bulk", { method: "POST", json: { lead_ids: selected } });
      setNote(`Analysed ${r.submitted} lead${r.submitted === 1 ? "" : "s"}.`); setSelected([]); load(); } catch (e: any) { setError(e.message); }
  }
  const pages = data ? Math.max(1, Math.ceil(data.total / data.page_size)) : 1;
  const yn = (k: "has_website" | "has_phone" | "has_email", yes: string, no: string) => (
    <Select aria-label={yes} value={f[k]} onChange={setFilter(k)}>
      <option value="">{yes.replace("Has ", "").replace(/^\w/, (c) => c.toUpperCase())}: any</option><option value="true">{yes}</option><option value="false">{no}</option>
    </Select>
  );

  return (
    <>
      <PageHeader title="Find leads" subtitle={data ? `${fmtNum(data.total)} ${data.total === 1 ? "business" : "businesses"}${active ? " match your filters" : ""}` : undefined}
        actions={canImport ? <Button onClick={() => setImporting(true)}><Upload size={16} />Import leads</Button> : undefined} />

      <div className="mb-4 grid gap-2 sm:grid-cols-2 lg:grid-cols-4 xl:grid-cols-6">
        <Input aria-label="Search" placeholder="Search name, domain, city" value={q} onChange={(e) => setQ(e.target.value)} className="xl:col-span-2" />
        <Select aria-label="Country" value={f.country} onChange={setFilter("country")}>
          <option value="">Country: any</option>{facets?.countries.map((c) => <option key={c} value={c}>{COUNTRY_NAMES[c] ?? c}</option>)}</Select>
        <Select aria-label="State or province" value={f.state} onChange={setFilter("state")}>
          <option value="">State: any</option>{facets?.states.map((c) => <option key={c}>{c}</option>)}</Select>
        <Select aria-label="City" value={f.city} onChange={setFilter("city")}>
          <option value="">City: any</option>{facets?.cities.map((c) => <option key={c}>{c}</option>)}</Select>
        <Select aria-label="Industry" value={f.industry} onChange={setFilter("industry")}>
          <option value="">Industry: any</option>{facets?.industries.map((c) => <option key={c}>{c}</option>)}</Select>
        <Select aria-label="Verification" value={f.verification_status} onChange={setFilter("verification_status")}>
          <option value="">Verification: any</option>{facets?.verification_statuses.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select>
        <Select aria-label="Stage" value={f.stage} onChange={setFilter("stage")}>
          <option value="">Stage: any</option>{STAGES.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select>
        {yn("has_website", "Has website", "No website")}
        {yn("has_phone", "Has phone", "No phone")}
        {yn("has_email", "Has email", "No email")}
        <Select aria-label="Source" value={f.source_type} onChange={setFilter("source_type")}>
          <option value="">Source: any</option>{facets?.sources.map((c) => <option key={c} value={c}>{label(c)}</option>)}</Select>
        <Select aria-label="Score band" value={f.band} onChange={setFilter("band")}>
          <option value="">Score band: any</option>{Object.entries(BAND_LABEL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
        <Select aria-label="Recommended service" value={f.service} onChange={setFilter("service")}>
          <option value="">Service: any</option>{Object.entries(SERVICES).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</Select>
        <Select aria-label="Minimum score" value={f.min_score} onChange={setFilter("min_score")}>
          <option value="">Score: any</option>{[40, 60, 80].map((n) => <option key={n} value={n}>{n}+</option>)}</Select>
        {active ? <Button variant="ghost" onClick={() => { setF(EMPTY); setQ(""); setPage(1); }}>Clear filters</Button> : null}
      </div>

      <ErrorNote>{error}</ErrorNote>
      {note && <p role="status" className="mb-3 text-sm text-lagoon-ink">{note}</p>}
      {canImport && selected.length > 0 && (
        <div className="mb-3 flex items-center gap-3 rounded border border-line bg-surface px-3 py-2 text-sm">
          <span>{selected.length} selected</span><Button size="sm" onClick={analyzeSelected}>Analyse selected</Button>
          <Button size="sm" variant="ghost" onClick={() => setSelected([])}>Clear</Button></div>)}
      <div className="overflow-x-auto rounded-lg bg-surface ring-1 ring-line">
        <table className="w-full min-w-[1000px] text-left text-sm">
          <thead className="border-b border-line text-[13px] text-muted">
            <tr>{canImport && <th className="w-8 px-4 py-2.5"><input type="checkbox" aria-label="Select all on this page" checked={!!data?.items.length && data.items.every((l) => selected.includes(l.id))}
              onChange={(e) => setSelected(e.target.checked ? data?.items.map((l) => l.id) ?? [] : [])} /></th>}
              {["Business", "Location", "Website", "Public contact", "Verification", "Score", "Stage", "Discovered"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr>
          </thead>
          <tbody className="divide-y divide-line/70">
            {data?.items.map((l) => (
              <tr key={l.id} className="hover:bg-canvas/60">
                {canImport && <td className="px-4 py-3"><input type="checkbox" aria-label={`Select ${l.name}`} checked={selected.includes(l.id)} onChange={(e) => setSelected(e.target.checked ? [...selected, l.id] : selected.filter((x) => x !== l.id))} /></td>}
                <td className="px-4 py-3"><Link href={`/leads/${l.id}`} className="font-medium text-ink hover:text-lagoon-ink hover:underline">{l.name}</Link>
                  <div className="text-xs text-muted">{l.industry ?? "No industry"}{l.source_count > 1 ? `, ${l.source_count} sources` : ""}</div></td>
                <td className="px-4 py-3">{[l.city, l.state].filter(Boolean).join(", ") || <span className="text-muted">Not given</span>}
                  <div className="text-xs text-muted">{l.country_code ? COUNTRY_NAMES[l.country_code] ?? l.country_code : ""}</div></td>
                <td className="px-4 py-3">{l.website ? <a href={l.website} target="_blank" rel="noopener noreferrer" className="text-lagoon-ink hover:underline">{l.website.replace(/^https?:\/\/(www\.)?/, "").replace(/\/$/, "")}</a> : <span className="text-muted">None listed</span>}</td>
                <td className="px-4 py-3 text-xs">{l.phone ?? <span className="text-muted">No phone</span>}<div>{l.email ?? <span className="text-muted">No email</span>}</div></td>
                <td className="px-4 py-3"><StatusBadge value={l.verification_status} /></td>
                <td className="px-4 py-3"><ScoreBadge score={l.lead_score} band={l.score_band} /></td>
                <td className="px-4 py-3">{label(l.stage)}</td>
                <td className="whitespace-nowrap px-4 py-3 text-muted">{fmtDate(l.first_discovered_at)}</td>
              </tr>
            ))}
          </tbody>
        </table>
        {data && data.items.length === 0 && (
          <div className="px-6 py-12 text-center text-sm text-muted">
            {active ? "No businesses match these filters." : "No leads yet."}
            {!active && canImport && <> <button className="text-lagoon-ink underline" onClick={() => setImporting(true)}>Import a file</button> to add some.</>}
          </div>
        )}
      </div>

      {data && data.total > data.page_size && (
        <div className="mt-4 flex items-center justify-between text-sm">
          <span className="text-muted">Page {page} of {pages}</span>
          <div className="flex gap-2">
            <Button variant="secondary" size="sm" disabled={page <= 1} onClick={() => setPage(page - 1)}>Previous</Button>
            <Button variant="secondary" size="sm" disabled={page >= pages} onClick={() => setPage(page + 1)}>Next</Button>
          </div>
        </div>
      )}
      <ImportDialog open={importing} onOpenChange={(o) => { setImporting(o); if (!o && params.get("import")) router.replace("/leads"); }}
        onDone={() => { load(); loadFacets(); }} />
    </>
  );
}

export default function LeadsPage() {
  return <Suspense fallback={<p className="text-sm text-muted">Loading</p>}><LeadsInner /></Suspense>;
}
