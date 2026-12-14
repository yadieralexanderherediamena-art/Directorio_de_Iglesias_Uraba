from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.models.entities import User, UserRole
from app.routers import admin, auth, pastor, payments, public


def ensure_superadmin() -> None:
    db = SessionLocal()
    try:
        exists = db.query(User).filter(User.role == UserRole.SUPER_ADMIN).first()
        if not exists:
            admin_user = User(
                email=settings.superadmin_email.lower(),
                hashed_password=hash_password(settings.superadmin_password),
                role=UserRole.SUPER_ADMIN,
                is_active=True,
            )
            db.add(admin_user)
            db.commit()
    finally:
        db.close()


@asynccontextmanager
async def lifespan(_: FastAPI):
    Base.metadata.create_all(bind=engine)
    ensure_superadmin()
    yield


app = FastAPI(
    title="Directorio Regional de Iglesias – Urabá / Colombia",
    version="1.0.0-mvp",
    lifespan=lifespan,
)

# Carpeta para almacenar y servir fotos subidas por los pastores
UPLOAD_DIR = Path("app/static/uploads")
UPLOAD_DIR.mkdir(parents=True, exist_ok=True)
app.mount("/static", StaticFiles(directory="app/static"), name="static")


@app.middleware("http")
async def security_headers_middleware(request: Request, call_next):
    response = await call_next(request)
    response.headers["X-Content-Type-Options"] = "nosniff"
    response.headers["X-Frame-Options"] = "SAMEORIGIN"
    response.headers["Referrer-Policy"] = "strict-origin-when-cross-origin"
    return response


@app.get("/health", tags=["Sistema"])
def health_check():
    return JSONResponse({"status": "ok", "env": settings.app_env})


app.include_router(public.router)
app.include_router(auth.router)
app.include_router(pastor.router)
app.include_router(admin.router)
app.include_router(payments.router)