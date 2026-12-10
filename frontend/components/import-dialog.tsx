"use client";
import { useEffect, useState } from "react";
import { api } from "@/lib/api";
import type { Country, ImportResult } from "@/lib/types";
import { Dialog } from "@/components/ui/dialog";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Select } from "@/components/ui/form";

export function ImportDialog({ open, onOpenChange, onDone }: { open: boolean; onOpenChange: (o: boolean) => void; onDone: () => void }) {
  const [countries, setCountries] = useState<Country[]>([]);
  const [country, setCountry] = useState("");
  const [file, setFile] = useState<File | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState("");
  const [result, setResult] = useState<ImportResult | null>(null);

  useEffect(() => { if (open) { api<Country[]>("/countries").then(setCountries).catch(() => {}); setResult(null); setError(""); setFile(null); } }, [open]);

  async function upload(e: React.FormEvent) {
    e.preventDefault();
    if (!file) return;
    setBusy(true); setError("");
    const fd = new FormData();
    fd.append("file", file);
    if (country) fd.append("default_country", country);
    try { setResult(await api<ImportResult>("/leads/import", { method: "POST", body: fd })); onDone(); }
    catch (err: any) { setError(err.message); }
    setBusy(false);
  }

  return (
    <Dialog open={open} onOpenChange={onOpenChange} title="Import leads"
      description="Upload a .csv or .xlsx file. A business name column is required.">
      {result ? (
        <div className="space-y-4">
          <p className="text-sm">
            <b>{result.created}</b> added, <b>{result.merged}</b> merged into existing leads, <b>{result.failed}</b> skipped
            out of {result.total_rows} rows.
          </p>
          {result.issues.length > 0 && (
            <div className="max-h-56 overflow-y-auto rounded border border-line text-sm">
              <ul className="divide-y divide-line">
                {result.issues.map((i, n) => (
                  <li key={n} className="px-3 py-2"><span className={i.level === "error" ? "text-rose" : "text-amber"}>Row {i.row}</span>: {i.message}</li>
                ))}
              </ul>
            </div>
          )}
          <Button onClick={() => onOpenChange(false)}>Done</Button>
        </div>
      ) : (
        <form onSubmit={upload} className="space-y-4">
          <Field label="File"><input type="file" required accept=".csv,.xlsx" onChange={(e) => setFile(e.target.files?.[0] ?? null)}
            className="block w-full text-sm file:mr-3 file:rounded file:border file:border-line file:bg-surface file:px-3 file:py-1.5 file:text-sm" /></Field>
          <Field label="Country for rows without one" hint="Used only when the file has no country column or the cell is empty.">
            <Select value={country} onChange={(e) => setCountry(e.target.value)}>
              <option value="">None (rows without a country are skipped)</option>
              {countries.map((c) => <option key={c.code} value={c.code}>{c.name}</option>)}
            </Select>
          </Field>
          <p className="text-xs leading-relaxed text-muted">
            Imported businesses start as Unverified. Phone numbers and emails found in a file are stored as public business
            contacts only; they do not count as consent to market to them.
          </p>
          <ErrorNote>{error}</ErrorNote>
          <Button type="submit" disabled={!file || busy}>{busy ? "Importing" : "Import file"}</Button>
        </form>
      )}
    </Dialog>
  );
}
