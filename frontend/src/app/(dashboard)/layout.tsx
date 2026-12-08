"use client";

import Link from "next/link";
import { useRouter } from "next/navigation";
import { useEffect } from "react";
import { ApiError, api } from "@/lib/api";
import { useAuthStore } from "@/stores/auth-store";
import { ThemeToggle } from "@/components/ui/theme-toggle";

export default function DashboardLayout({ children }: { children: React.ReactNode }) {
  const isAuthenticated = useAuthStore((s) => s.isAuthenticated);
  const hasHydrated = useAuthStore((s) => s.hasHydrated);
  const setAuthenticated = useAuthStore((s) => s.setAuthenticated);
  const router = useRouter();

  // replace: com push, o Voltar do navegador na tela de login cairia de novo no painel, que mandaria ao login outra vez
  useEffect(() => {
    if (hasHydrated && !isAuthenticated) {
      router.replace("/login");
    }
  }, [hasHydrated, isAuthenticated, router]);

  // O estado guardado no navegador não expira e o cookie dura 8 h: ao abrir o painel, o backend confirma a sessão.
  // Com 401, a flag cai e o efeito acima leva ao login; com o backend fora do ar, o painel fica.
  useEffect(() => {
    if (!hasHydrated || !useAuthStore.getState().isAuthenticated) return;
    let ativo = true;
    api.get<{ authenticated: boolean }>("/api/auth/session").catch((error: unknown) => {
      if (ativo && error instanceof ApiError && error.status === 401) setAuthenticated(false);
    });
    return () => {
      ativo = false;
    };
  }, [hasHydrated, setAuthenticated]);

  async function handleLogout() {
    await api.post("/api/auth/logout");
    setAuthenticated(false);
    router.push("/login");
  }

  if (!hasHydrated || !isAuthenticated) {
    return null;
  }

  return (
    <div className="dashboard-layout">
      <nav className="dashboard-nav">
        <span className="dashboard-brand">Admin</span>
        <div className="dashboard-links">
          <Link href="/">Voltar ao chat</Link>
          <Link href="/metricas">Métricas</Link>
          <Link href="/faq">FAQ</Link>
          <ThemeToggle />
          <button onClick={handleLogout} className="dashboard-logout">
            Sair
          </button>
        </div>
      </nav>
      <main className="page-container">{children}</main>
    </div>
  );
}
