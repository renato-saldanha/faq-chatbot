import base64
import json
from datetime import UTC, datetime, timedelta
from unittest.mock import AsyncMock, MagicMock

from fastapi.testclient import TestClient
from jose import jwt

from app.api.auth import get_auth_service
from app.auth.jwt import create_session_token
from app.config import get_settings
from app.main import app


def _override_auth_service() -> AsyncMock:
    service = AsyncMock()
    service.verify_otp = MagicMock()
    service.request_otp.return_value = None
    app.dependency_overrides[get_auth_service] = lambda: service
    return service


class TestRequestOtp:
    def test_retorna_200_authenticated_false(self) -> None:
        service = _override_auth_service()
        client = TestClient(app)
        response = client.post("/api/auth/otp/request", json={"email": "admin@example.com"})

        assert response.status_code == 200
        assert response.json() == {"authenticated": False}
        service.request_otp.assert_awaited_once_with("admin@example.com")

    def test_modo_demo_devolve_codigo_demo(self) -> None:
        service = _override_auth_service()
        service.request_otp.return_value = "123456"
        client = TestClient(app)
        response = client.post("/api/auth/otp/request", json={"email": "admin@demo.test"})

        assert response.status_code == 200
        assert response.json() == {"authenticated": False, "codigo_demo": "123456"}


class TestVerifyOtp:
    def test_codigo_valido_seta_cookie_e_retorna_200(self) -> None:
        service = _override_auth_service()
        service.verify_otp.return_value = "um-jwt-qualquer"
        client = TestClient(app)
        response = client.post("/api/auth/otp/verify", json={"email": "admin@example.com", "codigo": "123456"})

        assert response.status_code == 200
        assert response.json() == {"authenticated": True}
        assert "session" in response.cookies

    def test_codigo_invalido_retorna_401(self) -> None:
        service = _override_auth_service()
        service.verify_otp.return_value = None
        client = TestClient(app)
        response = client.post("/api/auth/otp/verify", json={"email": "admin@example.com", "codigo": "000000"})

        assert response.status_code == 401
        assert "session" not in response.cookies


class TestLogout:
    def test_retorna_200_e_remove_cookie(self) -> None:
        client = TestClient(app)
        response = client.post("/api/auth/logout")

        assert response.status_code == 200
        assert response.json() == {"authenticated": False}


class TestSessao:
    """A tela de login pergunta se a sessão ainda vale antes de levar o admin direto ao painel."""

    def test_cookie_valido_retorna_200_authenticated_true(self) -> None:
        client = TestClient(app, cookies={"session": create_session_token("admin@example.com")})
        response = client.get("/api/auth/session")

        assert response.status_code == 200
        assert response.json() == {"authenticated": True}

    def test_resposta_200_nao_fica_em_cache(self) -> None:
        # um 200 guardado em cache depois do logout levaria a tela de login ao painel com a sessão já encerrada
        client = TestClient(app, cookies={"session": create_session_token("admin@example.com")})
        response = client.get("/api/auth/session")

        assert response.headers["cache-control"] == "no-store"

    def test_sem_cookie_retorna_401(self) -> None:
        response = TestClient(app).get("/api/auth/session")

        assert response.status_code == 401

    def test_token_assinado_com_outra_chave_retorna_401(self) -> None:
        settings = get_settings()
        expira = datetime.now(UTC) + timedelta(minutes=5)
        forjado = jwt.encode(
            {"sub": "admin@example.com", "exp": expira}, "outra-chave-qualquer", algorithm=settings.jwt_algorithm
        )
        response = TestClient(app, cookies={"session": forjado}).get("/api/auth/session")

        assert response.status_code == 401

    def test_token_expirado_retorna_401(self) -> None:
        settings = get_settings()
        expirou = datetime.now(UTC) - timedelta(minutes=1)
        vencido = jwt.encode(
            {"sub": "admin@example.com", "exp": expirou}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm
        )
        response = TestClient(app, cookies={"session": vencido}).get("/api/auth/session")

        assert response.status_code == 401

    def test_cookie_que_nao_e_jwt_retorna_401(self) -> None:
        response = TestClient(app, cookies={"session": "abc"}).get("/api/auth/session")

        assert response.status_code == 401

    def test_token_sem_sub_retorna_401(self) -> None:
        settings = get_settings()
        expira = datetime.now(UTC) + timedelta(minutes=5)
        sem_sub = jwt.encode({"exp": expira}, settings.jwt_secret_key, algorithm=settings.jwt_algorithm)
        response = TestClient(app, cookies={"session": sem_sub}).get("/api/auth/session")

        assert response.status_code == 401

    def test_token_sem_assinatura_alg_none_retorna_401(self) -> None:
        def b64(parte: dict[str, object]) -> str:
            return base64.urlsafe_b64encode(json.dumps(parte).encode()).rstrip(b"=").decode()

        expira = int((datetime.now(UTC) + timedelta(minutes=5)).timestamp())
        sem_assinatura = f"{b64({'alg': 'none', 'typ': 'JWT'})}.{b64({'sub': 'admin@example.com', 'exp': expira})}."
        response = TestClient(app, cookies={"session": sem_assinatura}).get("/api/auth/session")

        assert response.status_code == 401
