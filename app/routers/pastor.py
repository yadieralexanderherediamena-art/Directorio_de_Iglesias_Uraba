import re
from pathlib import Path
from typing import Dict, List, Optional
from urllib.parse import urlencode
import uuid

from fastapi import APIRouter, Depends, File, Form, HTTPException, Request, UploadFile
from fastapi.responses import HTMLResponse, RedirectResponse
from fastapi.templating import Jinja2Templates
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.database import get_db
from app.core.security import require_pastor, sanitize_maps_embed_url
from app.models.entities import Church, Schedule, ScheduleType, Sermon, User, VisitRequest
from app.services.church_service import (
    CHURCH_DENOMINATIONS,
    DEFAULT_DRAFT_CHURCH_NAME,
    URABA_MUNICIPALITIES,
    add_schedule,
    add_sermon,
    build_unique_slug,
    update_church_profile,
)
from app.services.color_service import (
    extract_logo_palette,
    extract_palette_from_logo_url,
    normalize_hex_color,
)

router = APIRouter(prefix="/pastor", tags=["Panel del Pastor"])
templates = Jinja2Templates(directory="app/templates")

ALLOWED_IMAGE_EXTS = {".jpg", ".jpeg", ".png", ".webp"}
MAX_IMAGE_BYTES = 5 * 1024 * 1024  # 5 MB por foto


def _get_pastor_church(db: Session, user: User) -> Church:
    church = (
        db.query(Church)
        .options(
            joinedload(Church.schedules),
            joinedload(Church.sermons),
            joinedload(Church.visit_requests),
        )
        .filter(Church.id == user.church_id)
        .first()
    )
    if not church:
        raise HTTPException(status_code=404, detail="Iglesia asociada no encontrada")
    return church


async def _save_image(file: UploadFile, church_id: int) -> Optional[str]:
    if not file or not file.filename:
        return None
    ext = Path(file.filename).suffix.lower()
    if ext not in ALLOWED_IMAGE_EXTS:
        raise ValueError("Formato no permitido. Usa JPG, PNG o WEBP.")
    content = await file.read()
    if len(content) > MAX_IMAGE_BYTES:
        raise ValueError("La imagen supera el límite de 5 MB.")

    target_dir = Path("app/static/uploads") / f"church_{church_id}"
    target_dir.mkdir(parents=True, exist_ok=True)
    filename = f"{uuid.uuid4().hex}{ext}"
    (target_dir / filename).write_bytes(content)
    return f"/static/uploads/church_{church_id}/{filename}"


def _clean_maps_embed_url(raw_value: str) -> Optional[str]:
    """Extrae automáticamente la URL del atributo src si el pastor pega un <iframe> de Google Maps."""
    cleaned = (raw_value or "").strip()
    if not cleaned:
        return None
    if "<iframe" in cleaned.lower():
        iframe_src = re.search(r'src\s*=\s*["\']([^"\']+)["\']', cleaned, flags=re.IGNORECASE)
        if not iframe_src:
            raise ValueError(
                "No se encontró la URL en el código <iframe>. Copia el código completo desde Google Maps → Incorporar un mapa."
            )
        cleaned = iframe_src.group(1).strip()

    sanitized = sanitize_maps_embed_url(cleaned)
    if not sanitized:
        raise ValueError(
            "Enlace de Google Maps no válido. Usa Compartir → Incorporar un mapa y pega el enlace o el código <iframe>."
        )
    return sanitized


def _calculate_profile_completion(church: Church) -> Dict[str, object]:
    """Calcula el porcentaje de completitud del perfil de la iglesia y qué campos faltan."""
    name_val = (church.name or "").strip()
    address_val = (church.address or "").strip()
    has_real_name = bool(
        name_val
        and name_val.lower() != DEFAULT_DRAFT_CHURCH_NAME.lower()
        and "(por configurar)" not in name_val.lower()
    )
    items = [
        {
            "key": "name",
            "label": "Nombre de la iglesia",
            "done": has_real_name,
            "tab": "tab-profile",
        },
        {
            "key": "logo",
            "label": "Logo de la iglesia",
            "done": bool((church.logo_url or "").strip()),
            "tab": "tab-profile",
        },
        {
            "key": "description",
            "label": "Descripción",
            "done": bool((church.description or "").strip()),
            "tab": "tab-profile",
        },
        {
            "key": "address",
            "label": "Dirección física",
            "done": bool(address_val and address_val.lower() != "por definir"),
            "tab": "tab-profile",
        },
        {
            "key": "maps",
            "label": "Mapa de Google Maps",
            "done": bool((church.maps_embed_url or "").strip()),
            "tab": "tab-profile",
        },
        {
            "key": "contact",
            "label": "Teléfono / WhatsApp",
            "done": bool((church.pastor_contact or "").strip()),
            "tab": "tab-profile",
        },
        {
            "key": "schedules",
            "label": "Al menos 1 horario",
            "done": len(church.schedules) > 0,
            "tab": "tab-schedules",
        },
    ]
    completed_count = sum(1 for item in items if item["done"])
    total_count = len(items)
    percentage = round((completed_count / total_count) * 100) if total_count else 0
    return {
        "percentage": percentage,
        "completed_count": completed_count,
        "total_count": total_count,
        "is_complete": completed_count == total_count,
        "items": items,
        "missing": [item for item in items if not item["done"]],
    }


@router.get("", response_class=HTMLResponse)
def pastor_dashboard(
    request: Request,
    msg: str = "",
    error: str = "",
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    church = _get_pastor_church(db, current_user)
    profile_completion = _calculate_profile_completion(church)
    public_url = f"{str(request.base_url).rstrip('/')}/iglesia/{church.slug}"
    detected_palette = extract_palette_from_logo_url(church.logo_url, max_colors=5)
    return templates.TemplateResponse(
        request,
        "pastor_dashboard.html",
        {
            "church": church,
            "current_user": current_user,
            "schedule_types": [t.value for t in ScheduleType],
            "municipalities": URABA_MUNICIPALITIES,
            "denominations": CHURCH_DENOMINATIONS,
            "profile_completion": profile_completion,
            "public_url": public_url,
            "detected_palette": detected_palette,
            "msg": msg,
            "error": error,
            "payment": {
                "price": settings.monthly_price_cop,
                "nequi": settings.payment_nequi_number,
                "bank": settings.payment_bank_info,
                "whatsapp": settings.admin_whatsapp,
            },
        },
    )


@router.post("/profile")
async def pastor_update_profile(
    name: Optional[str] = Form(default=None),
    municipality: Optional[str] = Form(default=None),
    denomination: Optional[str] = Form(default=None),
    description: str = Form(""),
    announcements: str = Form(""),
    address: str = Form(""),
    maps_embed_url: str = Form(""),
    youtube_channel_url: str = Form(""),
    pastor_name: str = Form(""),
    pastor_bio: str = Form(""),
    pastor_years_ministry: int = Form(0),
    pastor_contact: str = Form(""),
    pastor_delegations: str = Form(""),
    primary_color: str = Form(""),
    secondary_color: str = Form(""),
    logo_file: Optional[UploadFile] = File(default=None),
    pastor_photo_file: Optional[UploadFile] = File(default=None),
    gallery_files: List[UploadFile] = File(default=[]),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    church = _get_pastor_church(db, current_user)
    old_name = church.name
    old_municipality = church.municipality

    if name is not None:
        cleaned_name = name.strip()[:150]
        if not cleaned_name:
            return RedirectResponse(
                url=f"/pastor?{urlencode({'tab': 'tab-profile', 'error': 'El nombre de la iglesia es obligatorio.'})}",
                status_code=303,
            )
        church.name = cleaned_name

    if municipality is not None:
        cleaned_municipality = municipality.strip()[:80]
        if cleaned_municipality not in URABA_MUNICIPALITIES:
            return RedirectResponse(
                url=f"/pastor?{urlencode({'tab': 'tab-profile', 'error': 'Selecciona un municipio válido de Urabá.'})}",
                status_code=303,
            )
        church.municipality = cleaned_municipality

    if denomination is not None:
        cleaned_denomination = denomination.strip()[:80]
        if cleaned_denomination not in CHURCH_DENOMINATIONS:
            return RedirectResponse(
                url=f"/pastor?{urlencode({'tab': 'tab-profile', 'error': 'Selecciona una categoría o denominación válida.'})}",
                status_code=303,
            )
        church.denomination = cleaned_denomination

    if not church.subscription_active and (
        church.name != old_name or church.municipality != old_municipality
    ):
        church.slug = build_unique_slug(
            db,
            church.name,
            church.municipality,
            exclude_church_id=church.id,
        )

    try:
        # 1. Procesar logo y paleta automática de 2 colores
        if logo_file and logo_file.filename:
            logo_bytes = await logo_file.read()
            await logo_file.seek(0)
            saved_logo = await _save_image(logo_file, church.id)
            if saved_logo:
                church.logo_url = saved_logo
                palette_info = extract_logo_palette(logo_bytes, max_colors=5)
                church.primary_color = str(palette_info["primary"])
                church.secondary_color = str(palette_info["secondary"])
        else:
            if primary_color.strip().startswith("#"):
                church.primary_color = normalize_hex_color(primary_color, church.effective_primary_color)
            if secondary_color.strip().startswith("#"):
                church.secondary_color = normalize_hex_color(secondary_color, church.effective_secondary_color)

        # 2. Procesar foto del pastor y galería
        new_pastor_photo = (
            await _save_image(pastor_photo_file, church.id)
            if pastor_photo_file and pastor_photo_file.filename
            else None
        )
        final_pastor_photo = new_pastor_photo or (church.pastor_photo_url or "")

        current_gallery = church.gallery_list
        for gf in gallery_files:
            if gf and gf.filename:
                saved_url = await _save_image(gf, church.id)
                if saved_url:
                    current_gallery.append(saved_url)
        final_gallery_str = "\n".join(current_gallery)
    except ValueError as exc:
        return RedirectResponse(url=f"/pastor?tab=tab-profile&error={str(exc)}", status_code=303)

    raw_maps = maps_embed_url.strip()
    if raw_maps:
        try:
            final_maps_url = _clean_maps_embed_url(raw_maps) or ""
        except ValueError as exc:
            return RedirectResponse(
                url=f"/pastor?{urlencode({'tab': 'tab-profile', 'error': str(exc)})}",
                status_code=303,
            )
    else:
        final_maps_url = church.maps_embed_url or ""

    update_church_profile(
        db,
        church,
        description=description,
        announcements=announcements,
        address=address.strip() or church.address,
        maps_embed_url=final_maps_url,
        gallery_urls=final_gallery_str,
        youtube_channel_url=youtube_channel_url,
        pastor_name=pastor_name.strip() or church.pastor_name,
        pastor_photo_url=final_pastor_photo,
        pastor_bio=pastor_bio,
        pastor_years_ministry=pastor_years_ministry,
        pastor_contact=pastor_contact,
        pastor_delegations=pastor_delegations,
    )
    db.commit()
    return RedirectResponse(
        url="/pastor?tab=tab-profile&msg=Perfil+y+marca+actualizados+correctamente",
        status_code=303,
    )


@router.post("/gallery/delete")
def pastor_delete_gallery_photo(
    photo_url: str = Form(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    church = _get_pastor_church(db, current_user)
    updated = [u for u in church.gallery_list if u != photo_url.strip()]
    church.gallery_urls = "\n".join(updated)
    db.commit()
    return RedirectResponse(
        url="/pastor?tab=tab-profile&msg=Foto+eliminada+de+la+galería",
        status_code=303,
    )


@router.post("/schedules")
def pastor_add_schedule(
    category: str = Form(...),
    day_of_week: str = Form(...),
    time_range: str = Form(...),
    notes: str = Form(""),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    add_schedule(
        db,
        current_user.church_id,
        category=category,
        day_of_week=day_of_week,
        time_range=time_range,
        notes=notes,
    )
    return RedirectResponse(url="/pastor?tab=tab-schedules&msg=Horario+agregado", status_code=303)


@router.post("/schedules/{schedule_id}/delete")
def pastor_delete_schedule(
    schedule_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    schedule = (
        db.query(Schedule)
        .filter(Schedule.id == schedule_id, Schedule.church_id == current_user.church_id)
        .first()
    )
    if not schedule:
        raise HTTPException(status_code=404, detail="Horario no encontrado")
    db.delete(schedule)
    db.commit()
    return RedirectResponse(url="/pastor?tab=tab-schedules&msg=Horario+eliminado", status_code=303)


@router.post("/sermons")
def pastor_add_sermon(
    title: str = Form(...),
    preacher: str = Form(...),
    youtube_url: str = Form(...),
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    try:
        add_sermon(
            db,
            current_user.church_id,
            title=title,
            preacher=preacher,
            youtube_url=youtube_url,
        )
    except ValueError as exc:
        return RedirectResponse(url=f"/pastor?tab=tab-sermons&error={str(exc)}", status_code=303)
    return RedirectResponse(url="/pastor?tab=tab-sermons&msg=Prédica+publicada", status_code=303)


@router.post("/sermons/{sermon_id}/delete")
def pastor_delete_sermon(
    sermon_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    sermon = (
        db.query(Sermon)
        .filter(Sermon.id == sermon_id, Sermon.church_id == current_user.church_id)
        .first()
    )
    if not sermon:
        raise HTTPException(status_code=404, detail="Prédica no encontrada")
    db.delete(sermon)
    db.commit()
    return RedirectResponse(url="/pastor?tab=tab-sermons&msg=Prédica+eliminada", status_code=303)


@router.post("/visits/{visit_id}/toggle")
def pastor_toggle_visit(
    visit_id: int,
    db: Session = Depends(get_db),
    current_user: User = Depends(require_pastor),
):
    visit = (
        db.query(VisitRequest)
        .filter(VisitRequest.id == visit_id, VisitRequest.church_id == current_user.church_id)
        .first()
    )
    if not visit:
        raise HTTPException(status_code=404, detail="Registro de visita no encontrado")
    visit.is_contacted = not visit.is_contacted
    db.commit()
    return RedirectResponse(
        url="/pastor?tab=tab-visits&msg=Estado+del+visitante+actualizado",
        status_code=303,
    )