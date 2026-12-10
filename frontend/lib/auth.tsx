"use client";
import { createContext, useCallback, useContext, useEffect, useState } from "react";
import { useRouter } from "next/navigation";
import { api, refreshSession, setToken } from "./api";
import type { Me } from "./types";

type Ctx = { me: Me | null; loading: boolean; signIn: (t: string) => Promise<void>; signOut: () => Promise<void> };
const AuthCtx = createContext<Ctx>(null as unknown as Ctx);
export const useAuth = () => useContext(AuthCtx);

export function AuthProvider({ children }: { children: React.ReactNode }) {
  const [me, setMe] = useState<Me | null>(null);
  const [loading, setLoading] = useState(true);

  useEffect(() => {
    (async () => {
      if (await refreshSession()) setMe(await api<Me>("/auth/me").catch(() => null));
      setLoading(false);
    })();
  }, []);

  const signIn = useCallback(async (token: string) => {
    setToken(token);
    setMe(await api<Me>("/auth/me"));
  }, []);
  const signOut = useCallback(async () => {
    await api("/auth/logout", { method: "POST" }).catch(() => {});
    setToken(null); setMe(null);
  }, []);
  return <AuthCtx.Provider value={{ me, loading, signIn, signOut }}>{children}</AuthCtx.Provider>;
}

export function useRequireAuth() {
  const { me, loading } = useAuth();
  const router = useRouter();
  useEffect(() => { if (!loading && !me) router.replace("/login"); }, [loading, me, router]);
  return { me, loading };
}
