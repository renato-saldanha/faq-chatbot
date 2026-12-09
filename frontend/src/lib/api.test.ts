import { afterEach, describe, expect, it, vi } from "vitest";
import { ApiError, api } from "./api";

describe("ApiError", () => {
  it("guarda o status e o corpo bruto, sem mudar a mensagem atual", () => {
    const erro = new ApiError(403, '{"bloqueado":true}');

    expect(erro.status).toBe(403);
    expect(erro.body).toBe('{"bloqueado":true}');
    expect(erro.message).toBe('Erro 403: {"bloqueado":true}');
  });
});

describe("api.post", () => {
  afterEach(() => {
    vi.unstubAllGlobals();
  });

  it("lança ApiError com o corpo da resposta quando o status não é 2xx", async () => {
    vi.stubGlobal(
      "fetch",
      vi.fn().mockResolvedValue({ ok: false, status: 403, text: async () => '{"bloqueado":true,"mensagem":"x"}' }),
    );

    const erro = await api.post("/api/chat/session").catch((e: unknown) => e);

    expect(erro).toBeInstanceOf(ApiError);
    expect((erro as ApiError).status).toBe(403);
    expect(JSON.parse((erro as ApiError).body)).toEqual({ bloqueado: true, mensagem: "x" });
  });
});
