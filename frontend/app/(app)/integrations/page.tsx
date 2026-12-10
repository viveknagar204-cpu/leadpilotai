"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { fmtDate } from "@/lib/utils";
import { PageHeader } from "@/components/page-header";
import { Card } from "@/components/ui/table";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input } from "@/components/ui/form";
import { cn } from "@/lib/utils";

type Integ = { provider: string; label: string; status: string; fields: string[]; values: Record<string, string | null>; last_tested_at: string | null; last_error: string | null };
const HELP: Record<string, string> = {
  google_places: "Used by Discovery. Create a key in Google Cloud with the Places API (New) enabled. Check Google's terms on storing Places data.",
  pagespeed: "Optional. Adds a Google PageSpeed mobile score to website reviews.",
  llm: "Optional. Polishes summaries. Provider is 'anthropic' or 'openai_compatible'; you must name the model. Output is checked and never replaces evidence.",
  smtp: "Required to send email. Use your own provider's SMTP details. Postal address is set under Outreach settings.",
  whatsapp: "Official WhatsApp Business Cloud API. Webhook URL to give Meta: /api/v1/webhooks/whatsapp. Business-initiated messages need approved templates.",
  n8n: "Optional. Receives events such as lead.hot and reply.received so you can build your own workflows.",
};
const STATUS: Record<string, string> = { connected: "bg-lagoon-soft text-lagoon-ink", configured: "bg-amber-soft text-amber", error: "bg-rose-soft text-rose", disconnected: "bg-canvas text-muted" };
const LABELS: Record<string, string> = { api_key: "API key", host: "Host", port: "Port", username: "Username", password: "Password", from_email: "From address", from_name: "From name",
  postal_address: "Postal address", access_token: "Access token", phone_number_id: "Phone number ID", app_secret: "App secret", verify_token: "Webhook verify token",
  webhook_url: "Webhook URL (https)", provider: "Provider", model: "Model", base_url: "Base URL (optional)" };

export default function IntegrationsPage() {
  const { me } = useAuth();
  const [items, setItems] = useState<Integ[]>([]);
  const [error, setError] = useState("");
  const load = useCallback(() => { api<Integ[]>("/integrations").then(setItems).catch((e) => setError(e.message)); }, []);
  useEffect(load, [load]);
  if (me && !["owner", "admin"].includes(me.role)) return <ErrorNote>Only owners and admins can manage integrations.</ErrorNote>;
  return (
    <>
      <PageHeader title="Integrations" subtitle="An integration shows Connected only after a real test with your credentials succeeds. Secrets are stored encrypted and never shown again." />
      <ErrorNote>{error}</ErrorNote>
      <div className="grid gap-6 xl:grid-cols-2">{items.map((i) => <Provider key={i.provider} item={i} onChange={load} />)}</div>
    </>
  );
}

function Provider({ item, onChange }: { item: Integ; onChange: () => void }) {
  const [vals, setVals] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState("");
  const [error, setError] = useState("");
  const secret = (f: string) => ["api_key", "password", "access_token", "app_secret", "verify_token", "webhook_url"].includes(f);
  async function call(kind: "save" | "test" | "remove") {
    setBusy(kind); setError("");
    try {
      if (kind === "save") { await api(`/integrations/${item.provider}`, { method: "PUT", json: { credentials: vals } }); setVals({}); }
      if (kind === "test") await api(`/integrations/${item.provider}/test`, { method: "POST" });
      if (kind === "remove") await api(`/integrations/${item.provider}`, { method: "DELETE" });
      onChange();
    } catch (e: any) { setError(e.message); }
    setBusy("");
  }
  return (
    <Card title={item.label} actions={<span className={cn("rounded-full px-2 py-0.5 text-xs font-medium", STATUS[item.status])}>{item.status === "disconnected" ? "Not connected" : item.status[0].toUpperCase() + item.status.slice(1)}</span>}>
      <p className="mb-3 text-sm text-muted">{HELP[item.provider]}</p>
      <div className="grid gap-3 sm:grid-cols-2">
        {item.fields.map((f) => (
          <Field key={f} label={LABELS[f] ?? f} hint={item.values[f] && secret(f) ? `Saved: ${item.values[f]}. Leave blank to keep.` : item.values[f] ? undefined : undefined}>
            <Input type={secret(f) ? "password" : "text"} autoComplete="off" value={vals[f] ?? (secret(f) ? "" : item.values[f] ?? "")} onChange={(e) => setVals({ ...vals, [f]: e.target.value })} />
          </Field>))}
      </div>
      {item.last_error && <p className="mt-3 text-sm text-rose">Last test failed: {item.last_error}</p>}
      {item.last_tested_at && <p className="mt-2 text-xs text-muted">Last tested {fmtDate(item.last_tested_at)}</p>}
      <ErrorNote>{error}</ErrorNote>
      <div className="mt-4 flex flex-wrap gap-2">
        <Button onClick={() => call("save")} disabled={!!busy || Object.keys(vals).length === 0}>{busy === "save" ? "Saving" : "Save"}</Button>
        <Button variant="secondary" onClick={() => call("test")} disabled={!!busy || item.status === "disconnected"}>{busy === "test" ? "Testing" : "Test connection"}</Button>
        {item.status !== "disconnected" && <Button variant="danger" onClick={() => call("remove")} disabled={!!busy}>Remove</Button>}
      </div>
    </Card>
  );
}
