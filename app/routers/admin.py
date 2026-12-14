from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import func, inspect, text
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import require_super_admin
from app.models.entities import Church, User, VisitRequest
from app.services.church_service import (
    URABA_MUNICIPALITIES,
    create_church_with_pastor,
    get_admin_stats,
)

router = APIRouter(prefix="/admin", tags=["Panel Super-Admin"])
templates = Jinja2Templates(directory="app/templates")


@router.get("", response_class=HTMLResponse)
def admin_dashboard(
    request: Request,
    msg: str = "",
    error: str = "",
    q: str = "",
    municipality: str = "",
    status: str = "ALL",
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
):
    churches = (
        db.query(Church)
        .options(joinedload(Church.users))
        .order_by(Church.created_at.desc())
        .all()
    )
    stats = get_admin_stats(db)
    stats["total_visit_requests"] = db.query(func.count(VisitRequest.id)).scalar() or 0

    church_auth = {}
    for c in churches:
        pastor_user = c.users[0] if c.users else None
        provider = (getattr(pastor_user, "auth_provider", None) or "local").lower() if pastor_user else "local"
        church_auth[c.id] = {
            "provider": provider,
            "email": pastor_user.email if pastor_user else "",
        }

    normalized_status = status.upper() if status.upper() in {"ALL", "ACTIVE", "PENDING"} else "ALL"
    return templates.TemplateResponse(
        request,
        "admin_dashboard.html",
        {
            "churches": churches,
            "church_auth": church_auth,
            "stats": stats,
            "municipalities": URABA_MUNICIPALITIES,
            "current_user": current_user,
            "msg": msg,
            "error": error,
            "q": q,
            "selected_municipality": municipality,
            "selected_status": normalized_status,
        },
    )


@router.post("/churches")
def admin_create_church(
    name: str = Form(...),
    delegation_name: str = Form(""),
    department: str = Form("Antioquia"),
    municipality: str = Form(...),
    address: str = Form(...),
    pastor_name: str = Form(...),
    pastor_email: str = Form(...),
    pastor_password: str = Form(...),
    db: Session = Depends(get_db),
    _: User = Depends(require_super_admin),
):
    try:
        create_church_with_pastor(
            db,
            name=name,
            delegation_name=delegation_name,
            department=department,
            municipality=municipality,
            address=address,
            pastor_name=pastor_name,
            pastor_email=pastor_email,
            pastor_password=pastor_password,
            subscription_active=True,
        )
    except ValueError as exc:
        return RedirectResponse(url=f"/admin?error={str(exc)}", status_code=303)
    return RedirectResponse(url="/admin?msg=Iglesia+y+cuenta+del+pastor+creadas", status_code=303)


@router.post("/churches/{church_id}/toggle")
def admin_toggle_subscription(
    church_id: int,
    db: Session = Depends(get_db),
    _: User = Depends(require_super_admin),
):
    church = db.query(Church).filter(Church.id == church_id).first()
    if not church:
        raise HTTPException(status_code=404, detail="Iglesia no encontrada")
    church.subscription_active = not church.subscription_active
    db.commit()
    status_label = "activada" if church.subscription_active else "suspendida"
    return RedirectResponse(url=f"/admin?msg=Suscripción+{status_label}", status_code=303)


@router.post("/churches/{church_id}/delete")
def delete_church(
    church_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_super_admin),
):
    inspector = inspect(db.bind)
    for table in inspector.get_table_names():
        if table == "churches":
            continue
        columns = [col["name"] for col in inspector.get_columns(table)]
        if "church_id" in columns:
            db.execute(text(f"DELETE FROM {table} WHERE church_id = :cid"), {"cid": church_id})

    db.execute(text("DELETE FROM churches WHERE id = :cid"), {"cid": church_id})
    db.commit()
    return RedirectResponse(url="/admin?msg=Iglesia+eliminada", status_code=303)