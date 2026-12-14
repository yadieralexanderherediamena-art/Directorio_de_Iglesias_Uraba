from typing import Optional
from urllib.parse import urlencode

from authlib.integrations.starlette_client import OAuth, OAuthError
from fastapi import APIRouter, Depends, Form, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session

from app.core.config import settings
from app.core.database import get_db
from app.core.security import COOKIE_NAME, create_access_token, verify_password
from app.models.entities import User, UserRole
from app.services.church_service import (
    DEFAULT_DRAFT_CHURCH_NAME,
    URABA_MUNICIPALITIES,
    register_pastor_with_draft_church,
)

router = APIRouter(tags=["Autenticación"])
templates = Jinja2Templates(directory="app/templates")

oauth = OAuth()
oauth.register(
    name="google",
    server_metadata_url="https://accounts.google.com/.well-known/openid-configuration",
    client_id=settings.google_client_id,
    client_secret=settings.google_client_secret,
    client_kwargs={"scope": "openid email profile"},
)


def _build_auth_redirect(user: User, redirect_url: Optional[str] = None) -> RedirectResponse:
    token = create_access_token(user.id, user.role.value)
    target = redirect_url or ("/admin" if user.role == UserRole.SUPER_ADMIN else "/pastor")
    response = RedirectResponse(url=target, status_code=303)
    response.set_cookie(
        key=COOKIE_NAME,
        value=token,
        httponly=True,
        samesite="lax",
        secure=(settings.app_env == "production"),
        max_age=settings.access_token_expire_minutes * 60,
    )
    return response


def _redirect_login_error(message: str) -> RedirectResponse:
    return RedirectResponse(url=f"/login?{urlencode({'error': message})}", status_code=303)


@router.get("/login", response_class=HTMLResponse)
def login_page(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse(request, "login.html", {"error": error})


@router.post("/login")
def login_submit(
    request: Request,
    email: str = Form(...),
    password: str = Form(...),
    db: Session = Depends(get_db),
):
    user = db.query(User).filter(User.email == email.strip().lower(), User.is_active.is_(True)).first()
    if user and user.auth_provider == "google" and not user.hashed_password:
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Esta cuenta fue registrada con Google. Usa el botón «Continuar con Google»."},
            status_code=401,
        )

    if not user or not verify_password(password, user.hashed_password):
        return templates.TemplateResponse(
            request,
            "login.html",
            {"error": "Credenciales inválidas. Verifica tu correo y contraseña."},
            status_code=401,
        )

    return _build_auth_redirect(user)


@router.get("/register", response_class=HTMLResponse)
def register_page(request: Request, error: Optional[str] = None):
    return templates.TemplateResponse(
        request,
        "register.html",
        {
            "error": error,
            "municipalities": URABA_MUNICIPALITIES,
            "form_data": {},
        },
    )


@router.post("/register")
def register_submit(
    request: Request,
    church_name: str = Form(...),
    municipality: str = Form("Apartadó"),
    pastor_name: str = Form(...),
    email: str = Form(...),
    password: str = Form(...),
    password_confirm: Optional[str] = Form(None),
    db: Session = Depends(get_db),
):
    form_data = {
        "church_name": church_name.strip(),
        "municipality": municipality.strip() or "Apartadó",
        "pastor_name": pastor_name.strip(),
        "email": email.strip().lower(),
    }

    error_msg: Optional[str] = None
    if not form_data["church_name"] or not form_data["pastor_name"] or not form_data["email"]:
        error_msg = "Completa todos los campos obligatorios."
    elif len(password) < 8:
        error_msg = "La contraseña debe tener al menos 8 caracteres."
    elif password_confirm is not None and password != password_confirm:
        error_msg = "Las contraseñas no coinciden."

    if error_msg:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": error_msg,
                "municipalities": URABA_MUNICIPALITIES,
                "form_data": form_data,
            },
            status_code=400,
        )

    try:
        user = register_pastor_with_draft_church(
            db,
            email=form_data["email"],
            pastor_name=form_data["pastor_name"],
            church_name=form_data["church_name"],
            municipality=form_data["municipality"],
            password=password,
            auth_provider="local",
        )
    except ValueError as exc:
        return templates.TemplateResponse(
            request,
            "register.html",
            {
                "error": str(exc),
                "municipalities": URABA_MUNICIPALITIES,
                "form_data": form_data,
            },
            status_code=400,
        )

    return _build_auth_redirect(user, redirect_url="/pastor")


@router.get("/auth/google")
async def auth_google(request: Request):
    if not settings.google_client_id or not settings.google_client_secret:
        return _redirect_login_error(
            "El inicio de sesión con Google no está configurado todavía en el servidor."
        )

    redirect_uri = str(request.url_for("auth_google_callback"))
    return await oauth.google.authorize_redirect(request, redirect_uri)


@router.get("/auth/google/callback", name="auth_google_callback")
async def auth_google_callback(request: Request, db: Session = Depends(get_db)):
    try:
        token = await oauth.google.authorize_access_token(request)
    except (OAuthError, Exception):
        return _redirect_login_error("No fue posible completar el acceso con Google. Intenta nuevamente.")

    userinfo = token.get("userinfo")
    if not userinfo:
        try:
            userinfo = await oauth.google.userinfo(token=token)
        except Exception:
            userinfo = None

    email = (userinfo or {}).get("email", "").strip().lower()
    if not email or (userinfo or {}).get("email_verified") is False:
        return _redirect_login_error("Tu cuenta de Google no devolvió un correo verificado.")

    user = db.query(User).filter(User.email == email).first()
    if user:
        if not user.is_active:
            return _redirect_login_error("Esta cuenta se encuentra desactivada.")
        return _build_auth_redirect(user)

    pastor_name = ((userinfo or {}).get("name") or email.split("@")[0]).strip()[:150]
    picture = ((userinfo or {}).get("picture") or "").strip()[:500] or None
    user = register_pastor_with_draft_church(
        db,
        email=email,
        pastor_name=pastor_name,
        church_name=DEFAULT_DRAFT_CHURCH_NAME,
        municipality="Apartadó",
        address="Por definir",
        password=None,
        auth_provider="google",
        pastor_photo_url=picture,
    )
    return _build_auth_redirect(user, redirect_url="/pastor")


@router.post("/logout")
def logout():
    response = RedirectResponse(url="/", status_code=303)
    response.delete_cookie(COOKIE_NAME)
    return response
