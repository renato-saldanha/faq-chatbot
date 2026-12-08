"use client";

import { useMutation } from "@tanstack/react-query";
import { useRouter } from "next/navigation";
import { useEffect, useState } from "react";
import { toast } from "sonner";
import { ApiError, api } from "@/lib/api";
import { useAuthStore } from "@/stores/auth-store";
import type { OtpRequestResponse } from "@/types/api";
import { VerifyForm } from "@/components/domain/verify-form";

export const DEMO_EMAIL = "admin@demo.test";

export function LoginForm() {
  const [email, setEmail] = useState(process.env.NEXT_PUBLIC_DEMO === "1" ? DEMO_EMAIL : "");
  const [step, setStep] = useState<"email" | "otp">("email");
  const [codigoDemo, setCodigoDemo] = useState<string | null>(null);
  const router = useRouter();
  const hasHydrated = useAuthStore((s) => s.hasHydrated);
  const setAuthenticated = useAuthStore((s) => s.setAuthenticated);

  // Quem já entrou e volta pelo "Painel interno" vai direto ao painel. O estado guardado no navegador não expira e o
  // cookie dura 8 h, então só o backend sabe se a sessão ainda vale. A consulta roda só ao abrir a tela e é descartada
  // quando o código é pedido: dali em diante quem decide é o VerifyForm, e uma resposta atrasada não o desfaz.
  useEffect(() => {
    if (!hasHydrated || step !== "email" || !useAuthStore.getState().isAuthenticated) return;
    let ativo = true;
    api
      .get<{ authenticated: boolean }>("/api/auth/session")
      .then(() => {
        if (ativo) router.replace("/faq");
      })
      .catch((error: unknown) => {
        // Só o 401 diz que a sessão venceu; com o backend fora do ar, o estado fica e a tela mostra o formulário.
        if (ativo && error instanceof ApiError && error.status === 401) setAuthenticated(false);
      });
    return () => {
      ativo = false;
    };
  }, [hasHydrated, step, router, setAuthenticated]);

  const mutation = useMutation({
    mutationFn: () => api.post<OtpRequestResponse | undefined>("/api/auth/otp/request", { email }),
    onSuccess: (data) => {
      setCodigoDemo(data?.codigo_demo ?? null);
      setStep("otp");
      toast.success(
        data?.codigo_demo
          ? "Modo demonstração: o código já está preenchido, é só verificar."
          : "Se o e-mail estiver correto, um código foi enviado.",
      );
    },
    onError: () => toast.error("Erro ao solicitar código. Tente novamente."),
  });

  if (step === "otp") {
    return <VerifyForm email={email} codigoDemo={codigoDemo} />;
  }

  return (
    <form
      className="auth-form"
      onSubmit={(e) => {
        e.preventDefault();
        mutation.mutate();
      }}
    >
      <label htmlFor="email">E-mail</label>
      <input
        id="email"
        type="email"
        value={email}
        onChange={(e) => setEmail(e.target.value)}
        required
        placeholder="seu@email.com"
      />
      <button type="submit" disabled={mutation.isPending}>
        Enviar código
      </button>
    </form>
  );
}
