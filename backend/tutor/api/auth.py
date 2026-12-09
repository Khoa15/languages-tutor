from fastapi import APIRouter, Depends, Request, Response
from fastapi.responses import JSONResponse
from pydantic import BaseModel, EmailStr, Field

from tutor.api.deps import client_ip, verify_csrf
from tutor.config import get_settings
from tutor.errors import ApiError
from tutor.security import cookie_names, new_csrf_token
from tutor.services import auth as auth_service

router = APIRouter(prefix="/auth", tags=["auth"])


class RegisterIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)
    ai_consent: bool = False


class LoginIn(BaseModel):
    email: EmailStr
    password: str = Field(min_length=1, max_length=256)


class AuthOut(BaseModel):
    user_id: str


def set_auth_cookies(response: Response, tokens: auth_service.IssuedTokens) -> None:
    s = get_settings()
    at, rt, _ = cookie_names()
    response.set_cookie(at, tokens.access_token, max_age=s.access_token_minutes * 60, httponly=True,
                        secure=s.cookie_secure, samesite="lax", path="/")  # fmt: skip
    response.set_cookie(rt, tokens.refresh_token, max_age=s.refresh_token_days * 86400, httponly=True,
                        secure=s.cookie_secure, samesite="strict", path="/")  # fmt: skip


def clear_auth_cookies(response: Response) -> None:
    s = get_settings()
    at, rt, _ = cookie_names()
    for name in (at, rt):
        response.delete_cookie(name, path="/", secure=s.cookie_secure, httponly=True)


def ensure_csrf_cookie(request: Request, response: Response) -> str:
    s = get_settings()
    _, _, name = cookie_names()
    token = request.cookies.get(name)
    if not token:
        token = new_csrf_token()
        # Readable by the SPA (double-submit); SameSite=Strict
        response.set_cookie(name, token, httponly=False, secure=s.cookie_secure, samesite="strict", path="/")
    return token


@router.get("/csrf")
async def csrf(request: Request, response: Response) -> dict:
    return {"csrf_token": ensure_csrf_cookie(request, response)}


@router.post("/register", status_code=201, dependencies=[Depends(verify_csrf)])
async def register(body: RegisterIn, request: Request, response: Response) -> AuthOut:
    tokens = await auth_service.register(body.email, body.password, body.ai_consent, client_ip(request))
    set_auth_cookies(response, tokens)
    return AuthOut(user_id=str(tokens.user_id))


@router.post("/login", dependencies=[Depends(verify_csrf)])
async def login(body: LoginIn, request: Request, response: Response) -> AuthOut:
    tokens = await auth_service.login(body.email, body.password, client_ip(request))
    set_auth_cookies(response, tokens)
    return AuthOut(user_id=str(tokens.user_id))


@router.post("/refresh", dependencies=[Depends(verify_csrf)])
async def refresh(request: Request, response: Response):
    _, rt, _ = cookie_names()
    try:
        tokens = await auth_service.refresh(request.cookies.get(rt))
    except ApiError as exc:
        failed = JSONResponse({"error": {"code": exc.code, "message": exc.message}}, status_code=exc.status)
        clear_auth_cookies(failed)
        return failed
    set_auth_cookies(response, tokens)
    return AuthOut(user_id=str(tokens.user_id))


@router.post("/logout", status_code=204, dependencies=[Depends(verify_csrf)])
async def logout(request: Request, response: Response) -> Response:
    _, rt, _ = cookie_names()
    await auth_service.logout(request.cookies.get(rt))
    clear_auth_cookies(response)
    response.status_code = 204
    return response
