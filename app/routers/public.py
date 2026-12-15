from typing import Optional

from fastapi import APIRouter, Depends, Form, HTTPException, Request
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy import or_
from sqlalchemy.orm import Session, joinedload

from app.core.database import get_db
from app.core.security import get_current_user_optional
from app.models.entities import Church, User, VisitRequest
from app.services.church_service import CHURCH_DENOMINATIONS

router = APIRouter(tags=["Directorio Público"])
templates = Jinja2Templates(directory="app/templates")

URABA_MUNICIPALITIES = [
    "Apartadó",
    "Arboletes",
    "Carepa",
    "Chigorodó",
    "Murindó",
    "Mutatá",
    "Necoclí",
    "San Juan de Urabá",
    "San Pedro de Urabá",
    "Turbo",
    "Vigía del Fuerte",
]


@router.get("/", response_class=HTMLResponse)
def public_directory(
    request: Request,
    q: str = "",
    municipality: str = "",
    denomination: str = "",
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    query = db.query(Church).filter(Church.subscription_active.is_(True))

    if municipality:
        query = query.filter(Church.municipality == municipality)
    if denomination.strip():
        query = query.filter(Church.denomination == denomination.strip())
    if q.strip():
        like = f"%{q.strip()}%"
        query = query.filter(
            or_(
                Church.name.ilike(like),
                Church.municipality.ilike(like),
                Church.denomination.ilike(like),
                Church.pastor_name.ilike(like),
                Church.description.ilike(like),
            )
        )

    churches = query.order_by(Church.name.asc()).all()
    return templates.TemplateResponse(
        request,
        "index.html",
        {
            "churches": churches,
            "municipalities": URABA_MUNICIPALITIES,
            "denominations": CHURCH_DENOMINATIONS,
            "selected_municipality": municipality,
            "selected_denomination": denomination,
            "denomination": denomination,
            "q": q,
            "current_user": current_user,
        },
    )


@router.get("/iglesia/{slug}", response_class=HTMLResponse)
def church_detail(
    request: Request,
    slug: str,
    db: Session = Depends(get_db),
    current_user: Optional[User] = Depends(get_current_user_optional),
):
    church = (
        db.query(Church)
        .options(joinedload(Church.schedules), joinedload(Church.sermons))
        .filter(Church.slug == slug, Church.subscription_active.is_(True))
        .first()
    )
    if not church:
        raise HTTPException(status_code=404, detail="Iglesia no encontrada o inactiva")

    return templates.TemplateResponse(
        request,
        "church_detail.html",
        {
            "church": church,
            "current_user": current_user,
        },
    )


@router.post("/iglesia/{slug}/visit")
def create_visit_request(
    slug: str,
    visitor_name: str = Form(...),
    visitor_phone: str = Form(...),
    preferred_day: str = Form("Este domingo"),
    notes: str = Form(""),
    db: Session = Depends(get_db),
):
    church = (
        db.query(Church)
        .filter(Church.slug == slug, Church.subscription_active.is_(True))
        .first()
    )
    if not church:
        raise HTTPException(status_code=404, detail="Iglesia no encontrada")

    visit = VisitRequest(
        church_id=church.id,
        visitor_name=visitor_name.strip(),
        visitor_phone=visitor_phone.strip(),
        preferred_day=preferred_day.strip(),
        notes=notes.strip()[:300],
    )
    db.add(visit)
    db.commit()
    return RedirectResponse(
        url=f"/iglesia/{slug}?visit_ok=1#planifica-visita",
        status_code=303,
    )