from contextlib import asynccontextmanager
from pathlib import Path

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from fastapi.staticfiles import StaticFiles
from sqlalchemy import text
from starlette.middleware.sessions import SessionMiddleware

from app.core.config import settings
from app.core.database import Base, SessionLocal, engine
from app.core.security import hash_password
from app.models.entities import User, UserRole
from app.routers import admin, auth, pastor, payments, public


def ensure_user_auth_columns() -> None:
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "sqlite":
            cols = conn.execute(text("PRAGMA table_info(users)")).fetchall()
            if not cols:
                return
            col_map = {row[1]: row for row in cols}
            has_auth_provider = "auth_provider" in col_map
            hashed_notnull = bool(col_map["hashed_password"][3]) if "hashed_password" in col_map else False
            if has_auth_provider and not hashed_notnull:
                return

            auth_provider_expr = "COALESCE(auth_provider, 'local')" if has_auth_provider else "'local'"
            conn.execute(
                text(
                    """
                    CREATE TABLE users_new (
                        id INTEGER NOT NULL PRIMARY KEY,
                        email VARCHAR(180) NOT NULL UNIQUE,
                        hashed_password VARCHAR(255),
                        auth_provider VARCHAR(30) NOT NULL DEFAULT 'local',
                        role VARCHAR(11) NOT NULL,
                        is_active BOOLEAN NOT NULL,
                        church_id INTEGER REFERENCES churches(id) ON DELETE CASCADE
                    )
                    """
                )
            )
            conn.execute(
                text(
                    f"""
                    INSERT INTO users_new (id, email, hashed_password, auth_provider, role, is_active, church_id)
                    SELECT id, email, hashed_password, {auth_provider_expr}, role, is_active, church_id
                    FROM users
                    """
                )
            )
            conn.execute(text("DROP TABLE users"))
            conn.execute(text("ALTER TABLE users_new RENAME TO users"))
            conn.execute(text("CREATE INDEX IF NOT EXISTS ix_users_id ON users (id)"))
            conn.execute(text("CREATE UNIQUE INDEX IF NOT EXISTS ix_users_email ON users (email)"))
        elif dialect == "postgresql":
            conn.execute(text("ALTER TABLE users ALTER COLUMN hashed_password DROP NOT NULL"))
            conn.execute(
                text(
                    "ALTER TABLE users ADD COLUMN IF NOT EXISTS auth_provider VARCHAR(30) NOT NULL DEFAULT 'local'"
                )
            )


def ensure_church_color_columns() -> None:
    dialect = engine.dialect.name
    with engine.begin() as conn:
        if dialect == "sqlite":
            cols = conn.execute(text("PRAGMA table_info(churches)")).fetchall()
            if not cols:
                return
            col_names = {row[1] for row in cols}
            if "secondary_color" not in col_names:
                conn.execute(
                    text("ALTER TABLE churches ADD COLUMN secondary_color VARCHAR(20) DEFAULT '#1e293b'")
                )
            if "denomination" not in col_names:
                conn.execute(
                    text(
                        "ALTER TABLE churches ADD COLUMN denomination VARCHAR(80) DEFAULT 'Cristiana Evangélica'"
                    )
                )
        elif dialect == "postgresql":
            conn.execute(
                text(
                    "ALTER TABLE churches ADD COLUMN IF NOT EXISTS secondary_color VARCHAR(20) DEFAULT '#1e293b'"
                )
            )
            conn.execute(
                text(
                    "ALTER TABLE churches ADD COLUMN IF NOT EXISTS denomination VARCHAR(80) DEFAULT 'Cristiana Evangélica'"
                )
            )


def ensure_superadmin() -> None:
    db = SessionLocal()
    try:
        exists = db.query(User).filter(User.role == UserRole.SUPER_ADMIN).first()
        if not exists:
            admin_user = User(
                email=settings.superadmin_email.lower(),
                hashed_password=hash_password(settings.superadmin_password),
                auth_provider="local",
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
    ensure_user_auth_columns()
    ensure_church_color_columns()
    ensure_superadmin()
    yield


app = FastAPI(
    title="Directorio Regional de Iglesias – Urabá / Colombia",
    version="1.0.0-mvp",
    lifespan=lifespan,
)

app.add_middleware(
    SessionMiddleware,
    secret_key=settings.secret_key,
    same_site="lax",
    https_only=(settings.app_env == "production"),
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