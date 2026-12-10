"use client";
import { useEffect, useState } from "react";
import { Bar, BarChart, CartesianGrid, ResponsiveContainer, Tooltip, XAxis, YAxis } from "recharts";
import { api, download } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { COUNTRY_NAMES, SERVICES, label } from "@/lib/types";
import { fmtNum } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { Card, DataTable } from "@/components/ui/table";
import { ErrorNote } from "@/components/ui/form";

type Row = { label: string; count: number };
const pct = (v: number | null | undefined) => (v === null || v === undefined ? "No data" : `${v}%`);

export default function AnalyticsPage() {
  const { me } = useAuth();
  const canExport = !!me && ["owner", "admin", "manager"].includes(me.role);
  const [r, setR] = useState<any>(null);
  const [err, setErr] = useState("");
  useEffect(() => { api("/analytics/reports").then(setR).catch((e) => setErr(e.message)); }, []);
  if (err) return <ErrorNote>{err}</ErrorNote>;
  if (!r) return <p className="text-sm text-muted">Loading</p>;
  const named = (rows: Row[], map?: Record<string, string>) => rows.map((x) => ({ ...x, label: map?.[x.label] ?? x.label }));
  const rates: [string, any][] = [["Verified", r.rates.verification_pct], ["Website opportunity", r.rates.website_opportunity_pct], ["Automation opportunity", r.rates.automation_opportunity_pct], ["Contact eligible", r.rates.contact_eligibility_pct]];
  const o = r.outreach, cv = r.conversion;
  return (
    <>
      <PageHeader title="Analytics" subtitle={`${fmtNum(r.total_leads)} leads. Percentages show No data when there is nothing to measure.`}
        actions={canExport ? <div className="flex gap-2"><Button variant="secondary" onClick={() => download("/exports/leads?format=csv", "leads.csv").catch((e) => setErr(e.message))}>Export CSV</Button>
          <Button variant="secondary" onClick={() => download("/exports/leads?format=xlsx", "leads.xlsx").catch((e) => setErr(e.message))}>Export Excel</Button></div> : undefined} />
      <dl className="mb-6 grid grid-cols-2 gap-px overflow-hidden rounded-lg bg-line ring-1 ring-line md:grid-cols-4">
        {rates.map(([k, v]) => <div key={k} className="bg-surface px-4 py-3"><dt className="text-[13px] text-muted">{k}</dt><dd className="mt-0.5 text-2xl font-semibold tabular-nums">{pct(v)}</dd></div>)}
      </dl>
      <div className="grid gap-6 xl:grid-cols-2">
        <Bars title="Leads by country" rows={named(r.leads_by_country, COUNTRY_NAMES)} />
        <Bars title="Leads by industry" rows={r.leads_by_industry} horizontal />
        <Bars title="Leads by city" rows={r.leads_by_city} horizontal />
        <Bars title="Leads by recommended service" rows={named(r.leads_by_recommended_service, SERVICES)} horizontal />
        <Bars title="Leads by source" rows={named(r.leads_by_source, { csv_import: "CSV import", google_places: "Google Places" })} />
        <Bars title="Pipeline funnel (current stage)" rows={r.funnel.filter((f: any) => f.count > 0).map((f: any) => ({ label: label(f.stage), count: f.count }))} horizontal />
      </div>
      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <Card title="Conversion"><ul className="space-y-2 text-sm">
          {[["Meeting conversion", cv.meeting_conversion_pct], ["Proposal conversion", cv.proposal_conversion_pct], ["Win rate", cv.win_rate_pct], ["Deal conversion", cv.deal_conversion_pct]].map(([k, v]) => <li key={k as string} className="flex justify-between"><span>{k}</span><span className="tabular-nums">{pct(v as any)}</span></li>)}</ul>
          <p className="mt-3 text-xs text-muted">{cv.note}</p></Card>
        <Card title="Outreach"><ul className="space-y-2 text-sm">
          {[["Messages sent", o.messages_sent], ["Delivered", o.delivered], ["Blocked by compliance checks", o.blocked_by_compliance], ["Replies", o.replies]].map(([k, v]) => <li key={k as string} className="flex justify-between"><span>{k}</span><span className="tabular-nums">{fmtNum(v as number)}</span></li>)}
          {[["Delivery rate", o.delivery_rate_pct], ["Reply rate", o.reply_rate_pct], ["Positive response rate", o.positive_response_rate_pct]].map(([k, v]) => <li key={k as string} className="flex justify-between"><span>{k}</span><span className="tabular-nums">{pct(v as any)}</span></li>)}</ul></Card>
      </div>
      <div className="mt-6 grid gap-6 xl:grid-cols-2">
        <section><h2 className="mb-2 font-semibold">Won revenue by country</h2>
          <DataTable heads={["Country", "Deals", "Revenue"]} empty={r.revenue_by_country.length === 0 ? "No won deals yet." : undefined} min={360}>
            {r.revenue_by_country.map((x: any) => <tr key={x.country + x.currency}><td className="px-4 py-3">{COUNTRY_NAMES[x.country] ?? x.country}</td><td className="px-4 py-3">{x.deals}</td><td className="px-4 py-3 tabular-nums">{x.currency} {fmtNum(x.revenue)}</td></tr>)}</DataTable></section>
        <section><h2 className="mb-2 font-semibold">Won revenue by service</h2>
          <DataTable heads={["Service", "Deals", "Revenue"]} empty={r.revenue_by_service.length === 0 ? "No won deals yet." : undefined} min={360}>
            {r.revenue_by_service.map((x: any) => <tr key={x.service + x.currency}><td className="px-4 py-3">{SERVICES[x.service] ?? label(x.service)}</td><td className="px-4 py-3">{x.deals}</td><td className="px-4 py-3 tabular-nums">{x.currency} {fmtNum(x.revenue)}</td></tr>)}</DataTable>
          <p className="mt-2 text-xs text-muted">Currencies are never added together.</p></section>
      </div>
    </>
  );
}

function Bars({ title, rows, horizontal }: { title: string; rows: Row[]; horizontal?: boolean }) {
  return (
    <Card title={title}>
      {rows.length === 0 ? <p className="py-8 text-sm text-muted">Nothing to show yet.</p> : (
        <div style={{ height: horizontal ? Math.max(180, rows.length * 30) : 240 }}>
          <ResponsiveContainer width="100%" height="100%">
            <BarChart data={rows} layout={horizontal ? "vertical" : "horizontal"} margin={horizontal ? { left: 28 } : undefined}>
              <CartesianGrid vertical={!horizontal} horizontal={horizontal ? false : true} stroke="#E8ECEF" />
              {horizontal ? <><XAxis type="number" allowDecimals={false} tickLine={false} axisLine={false} /><YAxis type="category" dataKey="label" width={140} tickLine={false} axisLine={false} /></>
                : <><XAxis dataKey="label" tickLine={false} axisLine={false} /><YAxis allowDecimals={false} tickLine={false} axisLine={false} width={32} /></>}
              <Tooltip cursor={{ fill: "#F3F5F7" }} /><Bar dataKey="count" name="Leads" fill="#0F7F82" radius={3} />
            </BarChart>
          </ResponsiveContainer>
        </div>)}
    </Card>
  );
}
