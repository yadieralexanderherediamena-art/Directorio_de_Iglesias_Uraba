from datetime import datetime, timezone
import enum
from typing import List, Optional

from sqlalchemy import Boolean, DateTime, Enum, ForeignKey, Index, Integer, String, Text
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.core.database import Base
from app.services.color_service import (
    DEFAULT_PRIMARY_COLOR,
    compute_contrast_color,
    generate_harmonic_secondary,
    normalize_hex_color,
)


class UserRole(str, enum.Enum):
    SUPER_ADMIN = "SUPER_ADMIN"
    PASTOR = "PASTOR"


class ScheduleType(str, enum.Enum):
    CULTO = "Culto"
    AYUNO = "Ayuno"
    VIGILIA = "Vigilia"
    EVENTO = "Evento Especial"


class Church(Base):
    __tablename__ = "churches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    name: Mapped[str] = mapped_column(String(150), nullable=False, index=True)
    slug: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    denomination: Mapped[Optional[str]] = mapped_column(
        String(80), nullable=True, default="Cristiana Evangélica", index=True
    )
    delegation_name: Mapped[Optional[str]] = mapped_column(String(150), nullable=True)
    department: Mapped[str] = mapped_column(String(80), nullable=False, default="Antioquia")
    municipality: Mapped[str] = mapped_column(String(80), nullable=False, index=True)
    address: Mapped[str] = mapped_column(String(255), nullable=False)
    description: Mapped[str] = mapped_column(Text, nullable=False, default="")
    announcements: Mapped[str] = mapped_column(Text, nullable=False, default="")
    maps_embed_url: Mapped[Optional[str]] = mapped_column(Text, nullable=True)
    gallery_urls: Mapped[str] = mapped_column(Text, nullable=False, default="")
    youtube_channel_url: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)

    # Perfil del Pastor
    pastor_name: Mapped[str] = mapped_column(String(150), nullable=False)
    pastor_photo_url: Mapped[Optional[str]] = mapped_column(String(500), nullable=True)
    logo_url: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    primary_color: Mapped[str] = mapped_column(String(20), nullable=False, default="#f59e0b")
    secondary_color: Mapped[Optional[str]] = mapped_column(String(20), nullable=True, default="#1e293b")
    pastor_bio: Mapped[str] = mapped_column(Text, nullable=False, default="")
    pastor_years_ministry: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    pastor_contact: Mapped[str] = mapped_column(String(120), nullable=False, default="")
    pastor_delegations: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    # Control de Suscripción (Modelo $100.000 COP/mes)
    subscription_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False, index=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    users: Mapped[List["User"]] = relationship("User", back_populates="church", cascade="all, delete-orphan")
    schedules: Mapped[List["Schedule"]] = relationship(
        "Schedule", back_populates="church", cascade="all, delete-orphan", order_by="Schedule.id"
    )
    sermons: Mapped[List["Sermon"]] = relationship(
        "Sermon", back_populates="church", cascade="all, delete-orphan", order_by="Sermon.created_at.desc()"
    )

    __table_args__ = (
        Index("ix_church_active_municipality", "subscription_active", "municipality"),
    )

    @property
    def gallery_list(self) -> List[str]:
        return [
            u.strip()
            for u in self.gallery_urls.splitlines()
            if u.strip().startswith(("http", "/static/"))
        ]

    @property
    def effective_primary_color(self) -> str:
        return normalize_hex_color(self.primary_color, DEFAULT_PRIMARY_COLOR)

    @property
    def effective_secondary_color(self) -> str:
        cleaned = (self.secondary_color or "").strip()
        if cleaned:
            normalized = normalize_hex_color(cleaned, "")
            if normalized:
                return normalized
        return generate_harmonic_secondary(self.effective_primary_color)

    @property
    def brand_contrast_color(self) -> str:
        return compute_contrast_color(self.effective_primary_color)

    @property
    def secondary_contrast_color(self) -> str:
        return compute_contrast_color(self.effective_secondary_color)


class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    email: Mapped[str] = mapped_column(String(180), unique=True, nullable=False, index=True)
    hashed_password: Mapped[Optional[str]] = mapped_column(String(255), nullable=True)
    auth_provider: Mapped[str] = mapped_column(String(30), nullable=False, default="local", server_default="local")
    role: Mapped[UserRole] = mapped_column(Enum(UserRole), nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)
    church_id: Mapped[Optional[int]] = mapped_column(
        Integer, ForeignKey("churches.id", ondelete="CASCADE"), nullable=True
    )

    church: Mapped[Optional[Church]] = relationship("Church", back_populates="users")


class Schedule(Base):
    __tablename__ = "schedules"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    church_id: Mapped[int] = mapped_column(Integer, ForeignKey("churches.id", ondelete="CASCADE"), nullable=False)
    category: Mapped[ScheduleType] = mapped_column(Enum(ScheduleType), nullable=False)
    day_of_week: Mapped[str] = mapped_column(String(40), nullable=False)
    time_range: Mapped[str] = mapped_column(String(60), nullable=False)
    notes: Mapped[str] = mapped_column(String(255), nullable=False, default="")

    church: Mapped[Church] = relationship("Church", back_populates="schedules")


class Sermon(Base):
    
    __tablename__ = "sermons"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    church_id: Mapped[int] = mapped_column(Integer, ForeignKey("churches.id", ondelete="CASCADE"), nullable=False)
    title: Mapped[str] = mapped_column(String(200), nullable=False)
    preacher: Mapped[str] = mapped_column(String(150), nullable=False)
    youtube_url: Mapped[str] = mapped_column(String(300), nullable=False)
    youtube_video_id: Mapped[str] = mapped_column(String(20), nullable=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    church: Mapped[Church] = relationship("Church", back_populates="sermons")
class PaymentStatus(str, enum.Enum):
    PENDING = "PENDING"
    APPROVED = "APPROVED"
    DECLINED = "DECLINED"
    VOIDED = "VOIDED"
    ERROR = "ERROR"


class Payment(Base):
    __tablename__ = "payments"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    church_id: Mapped[int] = mapped_column(Integer, ForeignKey("churches.id", ondelete="CASCADE"), nullable=False, index=True)
    reference: Mapped[str] = mapped_column(String(100), unique=True, nullable=False, index=True)
    amount_in_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="COP")
    status: Mapped[PaymentStatus] = mapped_column(Enum(PaymentStatus), nullable=False, default=PaymentStatus.PENDING)
    wompi_transaction_id: Mapped[Optional[str]] = mapped_column(String(120), nullable=True)
    payment_method_type: Mapped[Optional[str]] = mapped_column(String(60), nullable=True)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )
    updated_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True),
        default=lambda: datetime.now(timezone.utc),
        onupdate=lambda: datetime.now(timezone.utc),
    )

    church: Mapped[Church] = relationship("Church")

class VisitRequest(Base):
    __tablename__ = "visit_requests"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, index=True)
    church_id: Mapped[int] = mapped_column(Integer, ForeignKey("churches.id", ondelete="CASCADE"), nullable=False, index=True)
    visitor_name: Mapped[str] = mapped_column(String(120), nullable=False)
    visitor_phone: Mapped[str] = mapped_column(String(40), nullable=False)
    preferred_day: Mapped[str] = mapped_column(String(80), nullable=False, default="Este domingo")
    notes: Mapped[str] = mapped_column(String(300), nullable=False, default="")
    is_contacted: Mapped[bool] = mapped_column(Boolean, nullable=False, default=False)
    created_at: Mapped[datetime] = mapped_column(
        DateTime(timezone=True), default=lambda: datetime.now(timezone.utc)
    )

    church: Mapped[Church] = relationship("Church", backref="visit_requests")