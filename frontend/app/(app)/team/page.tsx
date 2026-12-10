"use client";
import { useCallback, useEffect, useState } from "react";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { label } from "@/lib/types";
import { PageHeader } from "@/components/page-header";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input, Select } from "@/components/ui/form";

type U = { id: string; email: string; full_name: string; role: string };

export default function TeamPage() {
  const { me } = useAuth();
  const [users, setUsers] = useState<U[]>([]);
  const [f, setF] = useState({ full_name: "", email: "", role: "sales", password: "" });
  const [error, setError] = useState("");
  const load = useCallback(() => { api<U[]>("/team/users").then(setUsers).catch((e) => setError(e.message)); }, []);
  useEffect(load, [load]);
  if (me && !["owner", "admin"].includes(me.role)) return <ErrorNote>Only owners and admins can manage the team.</ErrorNote>;

  async function add(e: React.FormEvent) {
    e.preventDefault(); setError("");
    try { await api("/team/users", { method: "POST", json: f }); setF({ full_name: "", email: "", role: "sales", password: "" }); load(); }
    catch (err: any) { setError(err.message); }
  }
  return (
    <>
      <PageHeader title="Team" subtitle="Everyone here sees only this organization's data." />
      <form onSubmit={add} className="mb-6 grid gap-3 rounded-lg bg-surface p-5 ring-1 ring-line sm:grid-cols-2 lg:grid-cols-5 lg:items-end">
        <Field label="Name"><Input required value={f.full_name} onChange={(e) => setF({ ...f, full_name: e.target.value })} /></Field>
        <Field label="Email"><Input required type="email" value={f.email} onChange={(e) => setF({ ...f, email: e.target.value })} /></Field>
        <Field label="Role"><Select value={f.role} onChange={(e) => setF({ ...f, role: e.target.value })}>
          {["admin", "manager", "sales", "viewer"].filter((r) => r !== "admin" || me?.role === "owner").map((r) => <option key={r} value={r}>{label(r)}</option>)}</Select></Field>
        <Field label="Temporary password" hint="At least 10 characters."><Input required minLength={10} type="password" value={f.password} onChange={(e) => setF({ ...f, password: e.target.value })} autoComplete="new-password" /></Field>
        <Button type="submit">Add member</Button>
      </form>
      <ErrorNote>{error}</ErrorNote>
      <div className="overflow-x-auto rounded-lg bg-surface ring-1 ring-line">
        <table className="w-full text-left text-sm">
          <thead className="border-b border-line text-[13px] text-muted"><tr>{["Name", "Email", "Role"].map((h) => <th key={h} className="px-4 py-2.5 font-medium">{h}</th>)}</tr></thead>
          <tbody className="divide-y divide-line/70">{users.map((u) => <tr key={u.id}><td className="px-4 py-3 font-medium">{u.full_name}</td><td className="px-4 py-3">{u.email}</td><td className="px-4 py-3">{label(u.role)}</td></tr>)}</tbody>
        </table>
      </div>
    </>
  );
}
