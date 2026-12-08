from fastapi import APIRouter, Depends, HTTPException, Response
from pydantic import BaseModel

from app.api._deps import require_admin_session
from app.auth.otp_store import OtpStore, get_otp_store
from app.config import Settings, get_settings
from app.services.auth_service import AuthService

router = APIRouter(prefix="/api/auth", tags=["auth"])

_SESSION_COOKIE_NAME = "session"


class OtpRequestBody(BaseModel):
    email: str


class OtpVerifyBody(BaseModel):
    email: str
    codigo: str


class AuthOkResponse(BaseModel):
    authenticated: bool


class OtpRequestResponse(AuthOkResponse):
    codigo_demo: str | None = None


def get_auth_service(
    otp_store: OtpStore = Depends(get_otp_store),
    settings: Settings = Depends(get_settings),
) -> AuthService:
    return AuthService(otp_store, settings)


@router.post("/otp/request", response_model=OtpRequestResponse, response_model_exclude_none=True)
async def request_otp(body: OtpRequestBody, service: AuthService = Depends(get_auth_service)) -> OtpRequestResponse:
    codigo_demo = await service.request_otp(body.email)
    return OtpRequestResponse(authenticated=False, codigo_demo=codigo_demo)


@router.post("/otp/verify", response_model=AuthOkResponse)
async def verify_otp(
    body: OtpVerifyBody,
    response: Response,
    service: AuthService = Depends(get_auth_service),
    settings: Settings = Depends(get_settings),
) -> AuthOkResponse:
    token = service.verify_otp(body.email, body.codigo)
    if token is None:
        raise HTTPException(status_code=401, detail="Código inválido ou expirado")

    response.set_cookie(
        key=_SESSION_COOKIE_NAME,
        value=token,
        httponly=True,
        secure=settings.cookie_secure,
        samesite="strict",
        max_age=8 * 60 * 60,
    )
    return AuthOkResponse(authenticated=True)


@router.get("/session", response_model=AuthOkResponse, dependencies=[Depends(require_admin_session)])
async def session(response: Response) -> AuthOkResponse:
    """Diz se o cookie de sessão ainda vale: a tela de login leva direto ao painel quem já está autenticado.

    Sem cookie, ou com o JWT inválido ou expirado, `require_admin_session` responde 401. O 200 vai com `no-store`
    porque, guardado em cache depois do logout, levaria a tela de login ao painel com a sessão já encerrada.
    """
    response.headers["Cache-Control"] = "no-store"
    return AuthOkResponse(authenticated=True)


@router.post("/logout", response_model=AuthOkResponse)
async def logout(response: Response) -> AuthOkResponse:
    response.delete_cookie(_SESSION_COOKIE_NAME)
    return AuthOkResponse(authenticated=False)
