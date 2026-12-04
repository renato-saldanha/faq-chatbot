from fastapi.testclient import TestClient

from app.main import app


def test_diag_ip_devolve_os_cabecalhos_da_propria_requisicao() -> None:
    client = TestClient(app)

    response = client.get(
        "/api/diag/ip",
        headers={"X-Forwarded-For": "203.0.113.7, 10.0.0.1", "X-Real-IP": "203.0.113.7"},
    )

    assert response.status_code == 200
    assert response.json() == {
        "x-forwarded-for": "203.0.113.7, 10.0.0.1",
        "x-real-ip": "203.0.113.7",
        "x-vercel-forwarded-for": None,
        "forwarded": None,
        "x-forwarded-host": None,
        "client_host": "testclient",
    }


def test_diag_ip_nao_pode_ficar_em_cache() -> None:
    response = TestClient(app).get("/api/diag/ip")

    assert response.headers["cache-control"] == "no-store"
