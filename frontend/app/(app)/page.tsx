"use client";
import Link from "next/link";
import { useEffect, useState } from "react";
import { Area, AreaChart, Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api } from "@/lib/api";
import { COUNTRY_NAMES, SERVICES, label, type Stats } from "@/lib/types";
import { fmtNum } from "@/lib/utils";
import { VERIFY_COLOR } from "@/components/badges";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { ErrorNote } from "@/components/ui/form";

const FIGURES: [string, string][] = [
  ["total_discovered", "Source records"], ["unique_businesses", "Unique businesses"], ["verified_businesses", "Business verified"],
  ["contact_verified_businesses", "Contact verified"], ["with_website", "With a website"], ["without_website", "No website listed"],
  ["analyzed", "Analysed"], ["hot_leads", "Hot leads"], ["warm_leads", "Warm leads"],
];

export default function Overview() {
  const [s, setS] = useState<Stats | null>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api<Stats>("/dashboard/stats").then(setS).catch((e) => setErr(e.message)); }, []);

  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!s) return <p className="text-sm text-muted">Loading</p>;
  const total = s.totals.unique_businesses;

  if (total === 0) {
    return (
      <>
        <PageHeader title="Overview" />
        <div className="max-w-xl rounded-lg border border-dashed border-line bg-surface p-8">
          <h2 className="text-lg font-semibold">No leads yet</h2>
          <p className="mt-2 text-sm leading-relaxed text-muted">
            Import a CSV or Excel file of businesses to get started. Each row keeps its source, duplicates are merged,
            and nothing is marked verified until it has actually been checked.
          </p>
          <Button asChild className="mt-4"><Link href="/leads?import=1">Import leads</Link></Button>
        </div>
      </>
    );
  }

  const verification = s.by_verification;
  return (
    <>
      <PageHeader title="Overview" subtitle="Counts come straight from your records." />

      <section aria-labelledby="ledger" className="mb-6 rounded-lg bg-surface p-5 ring-1 ring-line">
        <div className="mb-3 flex items-baseline justify-between">
          <h2 id="ledger" className="font-semibold">Verification ledger</h2>
          <span className="text-sm text-muted">{fmtNum(total)} unique businesses</span>
        </div>
        <div className="flex h-4 overflow-hidden rounded-full bg-canvas" role="img"
          aria-label={verification.map((v) => `${label(v.label)} ${v.count}`).join(", ")}>
          {verification.map((v) => (
            <div key={v.label} style={{ width: `${(v.count / total) * 100}%`, background: VERIFY_COLOR[v.label] ?? "#B9C3CC" }} />
          ))}
        </div>
        <ul className="mt-3 flex flex-wrap gap-x-6 gap-y-1 text-sm">
          {verification.map((v) => (
            <li key={v.label} className="flex items-center gap-2">
              <span className="h-2.5 w-2.5 rounded-full" style={{ background: VERIFY_COLOR[v.label] ?? "#B9C3CC" }} />
              {label(v.label)} <span className="text-muted">{fmtNum(v.count)} ({Math.round((v.count / total) * 100)}%)</span>
            </li>
          ))}
        </ul>
      </section>

      <dl className="mb-6 grid grid-cols-2 gap-px overflow-hidden rounded-lg bg-line ring-1 ring-line md:grid-cols-3 xl:grid-cols-9">
        {FIGURES.map(([k, name]) => (
          <div key={k} className="bg-surface px-4 py-3">
            <dt className="text-[13px] text-muted">{name}</dt>
            <dd className="mt-0.5 text-2xl font-semibold tabular-nums">{fmtNum(s.totals[k] ?? 0)}</dd>
          </div>
        ))}
      </dl>

      <div className="grid gap-6 xl:grid-cols-2">
        <Panel title="Businesses by country">
          <Chart><BarChart data={s.by_country.map((c) => ({ ...c, label: COUNTRY_NAMES[c.label] ?? c.label }))}>
            <CartesianGrid vertical={false} stroke="#E8ECEF" /><XAxis dataKey="label" tickLine={false} axisLine={false} />
            <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={32} /><Tooltip cursor={{ fill: "#F3F5F7" }} />
            <Bar dataKey="count" name="Businesses" fill="#0F7F82" radius={[3, 3, 0, 0]} />
          </BarChart></Chart>
        </Panel>
        <Panel title="Discovered in the last 30 days">
          {s.discovered_last_30_days.length === 0 ? <p className="py-10 text-sm text-muted">Nothing discovered in this period.</p> : (
            <Chart><AreaChart data={s.discovered_last_30_days}>
              <CartesianGrid vertical={false} stroke="#E8ECEF" /><XAxis dataKey="date" tickLine={false} axisLine={false} tickFormatter={(d) => d.slice(5)} />
              <YAxis allowDecimals={false} tickLine={false} axisLine={false} width={32} /><Tooltip />
              <Area dataKey="count" name="Businesses" stroke="#0F7F82" fill="#DDF1F1" />
            </AreaChart></Chart>
          )}
        </Panel>
        <Panel title="Top industries">
          {s.by_industry.length === 0 ? <p className="py-10 text-sm text-muted">No industry recorded on these leads yet.</p> : (
            <Chart height={Math.max(180, s.by_industry.length * 30)}><BarChart data={s.by_industry} layout="vertical" margin={{ left: 24 }}>
              <CartesianGrid horizontal={false} stroke="#E8ECEF" /><XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} />
              <YAxis type="category" dataKey="label" width={120} tickLine={false} axisLine={false} /><Tooltip cursor={{ fill: "#F3F5F7" }} />
              <Bar dataKey="count" name="Businesses" fill="#2C4C62" radius={[0, 3, 3, 0]} />
            </BarChart></Chart>
          )}
        </Panel>
        <Panel title="Service opportunities">
          {(s.opportunities ?? []).length === 0 ? <p className="py-10 text-sm text-muted">No analysed leads yet. Run an analysis from a lead or the AI intelligence page.</p> : (
            <Chart height={Math.max(180, s.opportunities.length * 30)}><BarChart data={s.opportunities.map((o) => ({ label: SERVICES[o.service] ?? o.service, count: o.count }))} layout="vertical" margin={{ left: 40 }}>
              <CartesianGrid horizontal={false} stroke="#E8ECEF" /><XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} />
              <YAxis type="category" dataKey="label" width={170} tickLine={false} axisLine={false} /><Tooltip cursor={{ fill: "#F3F5F7" }} />
              <Bar dataKey="count" name="Leads" fill="#B7791F" radius={[0, 3, 3, 0]} />
            </BarChart></Chart>)}
        </Panel>
        <Panel title="Pipeline stage">
          <ul className="space-y-2 text-sm">
            {s.by_stage.map((st) => (
              <li key={st.label} className="flex items-center justify-between border-b border-line/70 pb-2 last:border-0">
                <span>{label(st.label)}</span><span className="tabular-nums text-muted">{fmtNum(st.count)}</span>
              </li>
            ))}
          </ul>
        </Panel>
      </div>
    </>
  );
}

function Panel({ title, children }: { title: string; children: React.ReactNode }) {
  return <section className="rounded-lg bg-surface p-5 ring-1 ring-line"><h2 className="mb-4 font-semibold">{title}</h2>{children}</section>;
}
function Chart({ children, height = 240 }: { children: React.ReactElement; height?: number }) {
  return <div style={{ height }}><ResponsiveContainer width="100%" height="100%">{children}</ResponsiveContainer></div>;
}
