"use client";
import { useState } from "react";
import { useRouter } from "next/navigation";
import { api } from "@/lib/api";
import { useAuth } from "@/lib/auth";
import { Button } from "@/components/ui/button";
import { ErrorNote, Field, Input } from "@/components/ui/form";

export default function LoginPage() {
  const [mode, setMode] = useState<"signin" | "register">("signin");
  const [form, setForm] = useState({ organization_name: "", full_name: "", email: "", password: "" });
  const [error, setError] = useState("");
  const [busy, setBusy] = useState(false);
  const { signIn } = useAuth();
  const router = useRouter();
  const set = (k: string) => (e: React.ChangeEvent<HTMLInputElement>) => setForm({ ...form, [k]: e.target.value });

  async function submit(e: React.FormEvent) {
    e.preventDefault();
    setBusy(true); setError("");
    try {
      const body = mode === "signin" ? { email: form.email, password: form.password } : form;
      const t = await api<{ access_token: string }>(`/auth/${mode === "signin" ? "login" : "register"}`, { method: "POST", json: body });
      await signIn(t.access_token);
      router.replace("/");
    } catch (err: any) { setError(err.message); }
    setBusy(false);
  }

  return (
    <main className="grid min-h-screen md:grid-cols-[1fr_1.1fr]">
      <section className="flex flex-col justify-between bg-harbor p-8 text-harbor-text md:p-12">
        <div className="text-xl font-semibold tracking-tight text-white">LeadPilot AI</div>
        <div className="my-12 max-w-md">
          <h1 className="text-3xl font-semibold leading-tight text-white">Fewer leads, each one checked.</h1>
          <p className="mt-4 leading-relaxed">
            Every business keeps its source and collection date. Nothing is marked verified until it has been checked,
            and nobody is contacted without recorded consent.
          </p>
        </div>
        <p className="text-sm">India, United States and Canada.</p>
      </section>
      <section className="flex items-center justify-center p-6">
        <form onSubmit={submit} className="w-full max-w-sm space-y-4">
          <h2 className="text-2xl font-semibold">{mode === "signin" ? "Sign in" : "Create your workspace"}</h2>
          {mode === "register" && (<>
            <Field label="Organization name"><Input required value={form.organization_name} onChange={set("organization_name")} autoComplete="organization" /></Field>
            <Field label="Your name"><Input required value={form.full_name} onChange={set("full_name")} autoComplete="name" /></Field>
          </>)}
          <Field label="Work email"><Input required type="email" value={form.email} onChange={set("email")} autoComplete="email" /></Field>
          <Field label="Password" hint={mode === "register" ? "At least 10 characters." : undefined}>
            <Input required type="password" minLength={mode === "register" ? 10 : 1} value={form.password} onChange={set("password")}
              autoComplete={mode === "signin" ? "current-password" : "new-password"} />
          </Field>
          <ErrorNote>{error}</ErrorNote>
          <Button type="submit" className="w-full" disabled={busy}>{busy ? "Please wait" : mode === "signin" ? "Sign in" : "Create workspace"}</Button>
          <button type="button" className="text-sm text-lagoon-ink underline-offset-4 hover:underline"
            onClick={() => { setMode(mode === "signin" ? "register" : "signin"); setError(""); }}>
            {mode === "signin" ? "New here? Create a workspace" : "Already have a workspace? Sign in"}
          </button>
        </form>
      </section>
    </main>
  );
}
