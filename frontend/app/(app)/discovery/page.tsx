"use client";
import { useCallback, useEffect, useState } from "react";
import Link from "next/link";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { COUNTRY_NAMES, label, type Country } from "@/lib/types";
import { fmtDate } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { DataTable } from "@/components/ui/table";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";

type Campaign = { id: string; name: string; country_code: string; states: string[]; cities: string[]; industries: string[]; keywords: string[]; recurrence: string; status: string; last_run_at: string | null };
type Job = { id: string; campaign_id: string; status: string; queries: string[]; stats: any; error: string | null; started_at: string | null };
const csv = (v: string) => v.split(",").map((x) => x.trim()).filter(Boolean);

export default function DiscoveryPage() {
  const { me } = useAuth();
  const canRun = !!me && ["owner", "admin", "manager"].includes(me.role);
  const [camps, setCamps] = useState<Campaign[]>([]);
  const [jobs, setJobs] = useState<Job[]>([]);
  const [countries, setCountries] = useState<Country[]>([]);
  const [error, setError] = useState("");
  const [busy, setBusy] = useState<string | null>(null);
  const [f, setF] = useState({ name: "", country_code: "IN", states: "", cities: "", industries: "", keywords: "", recurrence: "none", max: "20" });

  const load = useCallback(() => {
    Promise.all([api("/campaigns"), api("/discovery/jobs"), api("/countries")]).then(([c, j, k]) => { setCamps(c); setJobs(j); setCountries(k); }).catch((e) => setError(e.message));
  }, []);
  useEffect(load, [load]);

  async function create(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try {
      await api("/campaigns", { method: "POST", json: { name: f.name, country_code: f.country_code, states: csv(f.states), cities: csv(f.cities), industries: csv(f.industries), keywords: csv(f.keywords), recurrence: f.recurrence, max_results_per_query: Number(f.max) } });
      setF({ ...f, name: "", cities: "", industries: "", keywords: "", states: "" }); load();
    } catch (err: any) { setError(err.message); }
  }
  async function run(id: string) {
    setBusy(id); setError("");
    try { await api("/discovery/start", { method: "POST", json: { campaign_id: id } }); load(); } catch (err: any) { setError(err.message); }
    setBusy(null);
  }
  const name = (id: string) => camps.find((c) => c.id === id)?.name ?? "Campaign";

  return (
    <>
      <PageHeader title="Discovery" subtitle="Find real businesses from Google Places. Nothing is created if the provider is disconnected or a call fails." />
      <ErrorNote>{error}</ErrorNote>
      {canRun && (
        <form onSubmit={create} className="mb-6 grid gap-3 rounded-lg bg-surface p-5 ring-1 ring-line sm:grid-cols-2 lg:grid-cols-4">
          <Field label="Campaign name"><Input required value={f.name} onChange={(e) => setF({ ...f, name: e.target.value })} placeholder="Indore dental clinics" /></Field>
          <Field label="Country"><Select value={f.country_code} onChange={(e) => setF({ ...f, country_code: e.target.value })}>{countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}</Select></Field>
          <Field label="States or provinces" hint="Comma separated"><Input value={f.states} onChange={(e) => setF({ ...f, states: e.target.value })} /></Field>
          <Field label="Cities" hint="Comma separated"><Input value={f.cities} onChange={(e) => setF({ ...f, cities: e.target.value })} /></Field>
          <Field label="Industries" hint="e.g. dental clinic, restaurant"><Input value={f.industries} onChange={(e) => setF({ ...f, industries: e.target.value })} /></Field>
          <Field label="Extra keywords"><Input value={f.keywords} onChange={(e) => setF({ ...f, keywords: e.target.value })} /></Field>
          <Field label="Repeat"><Select value={f.recurrence} onChange={(e) => setF({ ...f, recurrence: e.target.value })}><option value="none">Run once</option><option value="daily">Daily</option><option value="weekly">Weekly</option></Select></Field>
          <div className="flex items-end"><Button type="submit">Create campaign</Button></div>
        </form>)}

      <h2 className="mb-2 font-semibold">Campaigns</h2>
      <DataTable heads={["Name", "Where", "What", "Repeat", "Last run", ""]} empty={camps.length === 0 ? "No campaigns yet." : undefined}>
        {camps.map((c) => (
          <tr key={c.id}><td className="px-4 py-3 font-medium">{c.name}</td>
            <td className="px-4 py-3">{[...c.cities, ...c.states].join(", ") || "Whole country"}, {COUNTRY_NAMES[c.country_code] ?? c.country_code}</td>
            <td className="px-4 py-3">{[...c.industries, ...c.keywords].join(", ") || "Any business"}</td>
            <td className="px-4 py-3">{label(c.recurrence)}</td><td className="px-4 py-3 text-muted">{c.last_run_at ? fmtDate(c.last_run_at) : "Never"}</td>
            <td className="px-4 py-3 text-right">{canRun && <Button size="sm" disabled={busy === c.id} onClick={() => run(c.id)}>{busy === c.id ? "Running" : "Run now"}</Button>}</td></tr>))}
      </DataTable>

      <h2 className="mb-2 mt-8 font-semibold">Recent runs</h2>
      <DataTable heads={["Campaign", "Status", "Searches", "Found", "Added", "Merged", "Skipped"]} empty={jobs.length === 0 ? "Nothing has been run yet." : undefined} min={760}>
        {jobs.map((j) => (
          <tr key={j.id}><td className="px-4 py-3">{name(j.campaign_id)}</td>
            <td className="px-4 py-3"><span className={j.status === "completed" ? "text-lagoon-ink" : j.status === "failed" ? "text-rose" : "text-amber"}>{label(j.status)}</span>
              {j.error && <div className="max-w-xs text-xs text-muted">{j.error} {j.error.includes("not connected") && <Link href="/integrations" className="text-lagoon-ink underline">Open Integrations</Link>}</div>}
              {j.stats?.errors?.length > 0 && <div className="max-w-xs truncate text-xs text-muted" title={j.stats.errors.join("\n")}>{j.stats.errors[0]}</div>}</td>
            <td className="px-4 py-3 tabular-nums">{j.stats?.queries ?? 0}</td><td className="px-4 py-3 tabular-nums">{j.stats?.places_found ?? 0}</td>
            <td className="px-4 py-3 tabular-nums">{j.stats?.created ?? 0}</td><td className="px-4 py-3 tabular-nums">{j.stats?.merged ?? 0}</td><td className="px-4 py-3 tabular-nums">{j.stats?.failed ?? 0}</td></tr>))}
      </DataTable>
    </>
  );
}
