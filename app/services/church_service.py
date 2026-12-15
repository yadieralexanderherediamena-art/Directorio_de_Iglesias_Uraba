import re
import unicodedata
from typing import Dict, List, Optional

from sqlalchemy import func, or_
from sqlalchemy.orm import Session, joinedload

from app.core.config import settings
from app.core.security import extract_youtube_id, hash_password, sanitize_maps_embed_url
from app.models.entities import Church, Schedule, ScheduleType, Sermon, User, UserRole

DEFAULT_DRAFT_CHURCH_NAME = "Mi Iglesia (por configurar)"
DEFAULT_DENOMINATION = "Cristiana Evangélica"

CHURCH_DENOMINATIONS = [
    "Cristiana Evangélica",
    "Pentecostal",
    "Adventista",
    "Bautista",
    "Cuadrangular",
    "Católica",
    "Presbiteriana",
    "Interdenominacional",
]

URABA_MUNICIPALITIES = [
    "Turbo",
    "Apartadó",
    "Carepa",
    "Chigorodó",
    "Necoclí",
    "Mutatá",
    "San Pedro de Urabá",
    "San Juan de Urabá",
    "Arboletes",
    "Vigía del Fuerte",
    "Murindó",
]


def slugify(text: str) -> str:
    normalized = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode("ascii")
    slug = re.sub(r"[^a-zA-Z0-9]+", "-", normalized.lower()).strip("-")
    return slug or "iglesia"


def build_unique_slug(
    db: Session,
    name: str,
    municipality: str,
    exclude_church_id: Optional[int] = None,
) -> str:
    base = slugify(f"{name}-{municipality}")
    candidate = base
    counter = 1
    while True:
        query = db.query(Church).filter(Church.slug == candidate)
        if exclude_church_id is not None:
            query = query.filter(Church.id != exclude_church_id)
        if not query.first():
            return candidate
        candidate = f"{base}-{counter}"
        counter += 1


def list_active_churches(
    db: Session,
    municipality: Optional[str] = None,
    query: Optional[str] = None,
) -> List[Church]:
    stmt = (
        db.query(Church)
        .options(joinedload(Church.schedules), joinedload(Church.sermons))
        .filter(Church.subscription_active.is_(True))
    )
    if municipality:
        stmt = stmt.filter(func.lower(Church.municipality) == municipality.strip().lower())
    if query:
        like_term = f"%{query.strip()}%"
        stmt = stmt.filter(
            or_(
                Church.name.ilike(like_term),
                Church.delegation_name.ilike(like_term),
                Church.pastor_name.ilike(like_term),
                Church.municipality.ilike(like_term),
            )
        )
    return stmt.order_by(Church.municipality.asc(), Church.name.asc()).all()


def get_active_church_by_slug(db: Session, slug: str) -> Optional[Church]:
    return (
        db.query(Church)
        .options(joinedload(Church.schedules), joinedload(Church.sermons))
        .filter(Church.slug == slug, Church.subscription_active.is_(True))
        .first()
    )


def create_church_with_pastor(
    db: Session,
    *,
    name: str,
    delegation_name: str,
    department: str,
    municipality: str,
    address: str,
    pastor_name: str,
    pastor_email: str,
    pastor_password: str,
    subscription_active: bool = True,
) -> Church:
    existing_user = db.query(User).filter(User.email == pastor_email.strip().lower()).first()
    if existing_user:
        raise ValueError("El correo del pastor ya está registrado.")

    church = Church(
        name=name.strip(),
        slug=build_unique_slug(db, name, municipality),
        delegation_name=delegation_name.strip() or None,
        department=department.strip() or "Antioquia",
        municipality=municipality.strip(),
        address=address.strip(),
        pastor_name=pastor_name.strip(),
        subscription_active=subscription_active,
    )
    db.add(church)
    db.flush()

    pastor_user = User(
        email=pastor_email.strip().lower(),
        hashed_password=hash_password(pastor_password),
        auth_provider="local",
        role=UserRole.PASTOR,
        church_id=church.id,
        is_active=True,
    )
    db.add(pastor_user)
    db.commit()
    db.refresh(church)
    return church


def register_pastor_with_draft_church(
    db: Session,
    *,
    email: str,
    pastor_name: str,
    church_name: str,
    municipality: str = "Apartadó",
    address: str = "Por definir",
    password: Optional[str] = None,
    auth_provider: str = "local",
    pastor_photo_url: Optional[str] = None,
) -> User:
    normalized_email = email.strip().lower()
    existing_user = db.query(User).filter(User.email == normalized_email).first()
    if existing_user:
        raise ValueError("Este correo electrónico ya está registrado.")

    clean_church_name = (church_name.strip() or f"Iglesia de {pastor_name.strip()}")[:150]
    clean_municipality = (municipality.strip() or "Apartadó")[:80]
    clean_address = (address.strip() or "Por definir")[:255]
    clean_pastor_name = (pastor_name.strip() or normalized_email.split("@")[0])[:150]

    church = Church(
        name=clean_church_name,
        slug=build_unique_slug(db, clean_church_name, clean_municipality),
        delegation_name=None,
        department="Antioquia",
        municipality=clean_municipality,
        address=clean_address,
        pastor_name=clean_pastor_name,
        pastor_photo_url=(pastor_photo_url.strip()[:500] if pastor_photo_url else None),
        subscription_active=False,
    )
    db.add(church)
    db.flush()

    user = User(
        email=normalized_email,
        hashed_password=hash_password(password) if password else None,
        auth_provider=auth_provider,
        role=UserRole.PASTOR,
        church_id=church.id,
        is_active=True,
    )
    db.add(user)
    db.commit()
    db.refresh(user)
    return user


def update_church_profile(
    db: Session,
    church: Church,
    *,
    description: str,
    announcements: str,
    address: str,
    maps_embed_url: str,
    gallery_urls: str,
    youtube_channel_url: str,
    pastor_name: str,
    pastor_photo_url: str,
    pastor_bio: str,
    pastor_years_ministry: int,
    pastor_contact: str,
    pastor_delegations: str,
) -> Church:
    church.description = description.strip()
    church.announcements = announcements.strip()
    church.address = address.strip()
    church.maps_embed_url = sanitize_maps_embed_url(maps_embed_url)
    church.gallery_urls = gallery_urls.strip()
    church.youtube_channel_url = youtube_channel_url.strip() or None
    church.pastor_name = pastor_name.strip()
    church.pastor_photo_url = pastor_photo_url.strip() or None
    church.pastor_bio = pastor_bio.strip()
    church.pastor_years_ministry = max(0, pastor_years_ministry)
    church.pastor_contact = pastor_contact.strip()
    church.pastor_delegations = pastor_delegations.strip()
    db.commit()
    db.refresh(church)
    return church


def add_schedule(
    db: Session,
    church_id: int,
    *,
    category: str,
    day_of_week: str,
    time_range: str,
    notes: str,
) -> Schedule:
    schedule = Schedule(
        church_id=church_id,
        category=ScheduleType(category),
        day_of_week=day_of_week.strip(),
        time_range=time_range.strip(),
        notes=notes.strip(),
    )
    db.add(schedule)
    db.commit()
    db.refresh(schedule)
    return schedule


def add_sermon(
    db: Session,
    church_id: int,
    *,
    title: str,
    preacher: str,
    youtube_url: str,
) -> Sermon:
    video_id = extract_youtube_id(youtube_url)
    if not video_id:
        raise ValueError("Enlace de YouTube no válido. Usa un link de youtube.com o youtu.be.")
    sermon = Sermon(
        church_id=church_id,
        title=title.strip(),
        preacher=preacher.strip(),
        youtube_url=youtube_url.strip(),
        youtube_video_id=video_id,
    )
    db.add(sermon)
    db.commit()
    db.refresh(sermon)
    return sermon


def get_admin_stats(db: Session) -> Dict[str, int]:
    total = db.query(func.count(Church.id)).scalar() or 0
    active = db.query(func.count(Church.id)).filter(Church.subscription_active.is_(True)).scalar() or 0
    suspended = total - active
    municipalities = db.query(func.count(func.distinct(Church.municipality))).scalar() or 0
    return {
        "total_churches": total,
        "active_churches": active,
        "suspended_churches": suspended,
        "municipalities_covered": municipalities,
        "estimated_mrr_cop": active * settings.monthly_price_cop,
    }