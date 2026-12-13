"""SQLAlchemy ORM models for ApniSawari."""
from __future__ import annotations

import enum
from datetime import date, datetime, timezone

from sqlalchemy import (
    Boolean, Date, DateTime, Enum as SAEnum, Float, ForeignKey, Integer, String, Text,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database import Base


def utcnow() -> datetime:
    """Naive UTC timestamp (SQLite does not keep tz info)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


def _average(values: list[int]) -> float | None:
    return round(sum(values) / len(values), 1) if values else None


def _newest_first_key(row) -> int:
    """Rows not yet flushed (id is None) are the newest."""
    return row.id if row.id is not None else 1 << 62


# --------------------------------------------------------------------------- enums
class LabeledEnum(str, enum.Enum):
    @property
    def label(self) -> str:
        return self.value.replace("_", " ").title()

    def __str__(self) -> str:  # so templates print the value, not "Class.MEMBER"
        return self.value


def str_enum(enum_cls: type[enum.Enum]) -> SAEnum:
    return SAEnum(
        enum_cls,
        native_enum=False,
        length=20,
        values_callable=lambda members: [m.value for m in members],
    )


class Role(LabeledEnum):
    HOST = "host"
    RENTER = "renter"
    ADMIN = "admin"


class VerificationStatus(LabeledEnum):
    UNVERIFIED = "unverified"
    PENDING = "pending"
    VERIFIED = "verified"
    REJECTED = "rejected"


class CarStatus(LabeledEnum):
    PENDING = "pending"
    APPROVED = "approved"
    REJECTED = "rejected"
    INACTIVE = "inactive"


class Transmission(LabeledEnum):
    MANUAL = "manual"
    AUTOMATIC = "automatic"


class FuelType(LabeledEnum):
    PETROL = "petrol"
    HIGH_OCTANE = "high_octane"
    DIESEL = "diesel"
    HYBRID = "hybrid"


class BookingStatus(LabeledEnum):
    PENDING = "pending"
    CONFIRMED = "confirmed"
    REJECTED = "rejected"
    CANCELLED = "cancelled"
    ACTIVE = "active"
    COMPLETED = "completed"


class DocumentType(LabeledEnum):
    CNIC_FRONT = "cnic_front"
    CNIC_BACK = "cnic_back"
    DRIVING_LICENSE = "driving_license"
    VEHICLE_REGISTRATION = "vehicle_registration"
    VEHICLE_INSURANCE = "vehicle_insurance"

    @property
    def label(self) -> str:
        return {
            "cnic_front": "CNIC (front)",
            "cnic_back": "CNIC (back)",
            "driving_license": "Driving licence",
            "vehicle_registration": "Registration book / smart card",
            "vehicle_insurance": "Insurance certificate",
        }[self.value]


class Authority(LabeledEnum):
    POLICE = "police"
    TRAFFIC = "traffic"
    EXCISE = "excise"

    @property
    def label(self) -> str:
        return {
            "police": "Police (character / stolen-vehicle record)",
            "traffic": "Traffic police (licence & challans)",
            "excise": "Excise & Taxation (registration & token tax)",
        }[self.value]


class CheckStatus(LabeledEnum):
    PENDING = "pending"
    CLEAR = "clear"
    FLAGGED = "flagged"


class HandoverKind(LabeledEnum):
    PICKUP = "pickup"
    RETURN = "return"


class DisputeStatus(LabeledEnum):
    OPEN = "open"
    RESOLVED = "resolved"
    DISMISSED = "dismissed"


# --------------------------------------------------------------------------- users
class User(Base):
    __tablename__ = "users"

    id: Mapped[int] = mapped_column(primary_key=True)
    full_name: Mapped[str] = mapped_column(String(120))
    email: Mapped[str] = mapped_column(String(255), unique=True, index=True)
    phone: Mapped[str] = mapped_column(String(20))
    password_hash: Mapped[str] = mapped_column(String(255))
    role: Mapped[Role] = mapped_column(str_enum(Role), index=True)
    city: Mapped[str] = mapped_column(String(60), default="")

    cnic_number: Mapped[str | None] = mapped_column(String(15), unique=True)
    license_number: Mapped[str | None] = mapped_column(String(40))
    license_expiry: Mapped[date | None] = mapped_column(Date)
    verification_status: Mapped[VerificationStatus] = mapped_column(
        str_enum(VerificationStatus), default=VerificationStatus.UNVERIFIED, index=True
    )
    verification_note: Mapped[str | None] = mapped_column(Text)
    verified_at: Mapped[datetime | None] = mapped_column(DateTime)

    is_active: Mapped[bool] = mapped_column(Boolean, default=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    documents: Mapped[list[Document]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="Document.user_id"
    )
    compliance_checks: Mapped[list[ComplianceCheck]] = relationship(
        back_populates="user", cascade="all, delete-orphan", foreign_keys="ComplianceCheck.user_id"
    )
    cars: Mapped[list[Car]] = relationship(back_populates="host")
    bookings: Mapped[list[Booking]] = relationship(back_populates="renter")
    hosted_reviews: Mapped[list[Review]] = relationship(
        back_populates="host", foreign_keys="Review.host_id", order_by="Review.created_at.desc()"
    )

    @property
    def host_rating_count(self) -> int:
        return len([r for r in self.hosted_reviews if not r.is_hidden])

    @property
    def host_rating_avg(self) -> float | None:
        return _average([r.host_rating for r in self.hosted_reviews if not r.is_hidden])

    @property
    def is_admin(self) -> bool:
        return self.role == Role.ADMIN

    @property
    def is_host(self) -> bool:
        return self.role == Role.HOST

    @property
    def is_renter(self) -> bool:
        return self.role == Role.RENTER

    @property
    def is_verified(self) -> bool:
        return self.is_admin or self.verification_status == VerificationStatus.VERIFIED

    @property
    def first_name(self) -> str:
        return self.full_name.split()[0] if self.full_name else ""

    @property
    def initials(self) -> str:
        parts = self.full_name.split()
        return "".join(p[0] for p in parts[:2]).upper() or "?"

    @property
    def masked_phone(self) -> str:
        return f"{self.phone[:4]}*****{self.phone[-2:]}" if len(self.phone) > 6 else "*******"

    def document(self, doc_type: DocumentType) -> Document | None:
        matches = [d for d in self.documents if d.doc_type == doc_type]
        return max(matches, key=_newest_first_key) if matches else None


class Document(Base):
    """An uploaded verification document (identity or vehicle)."""

    __tablename__ = "documents"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    car_id: Mapped[int | None] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    doc_type: Mapped[DocumentType] = mapped_column(str_enum(DocumentType))
    file_path: Mapped[str] = mapped_column(String(255))
    original_name: Mapped[str] = mapped_column(String(255))
    content_type: Mapped[str] = mapped_column(String(100), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    user: Mapped[User | None] = relationship(back_populates="documents", foreign_keys=[user_id])
    car: Mapped[Car | None] = relationship(back_populates="documents")

    @property
    def is_pdf(self) -> bool:
        return self.file_path.lower().endswith(".pdf")


class ComplianceCheck(Base):
    """Result of a background check against Police / Traffic / Excise records."""

    __tablename__ = "compliance_checks"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    car_id: Mapped[int | None] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    authority: Mapped[Authority] = mapped_column(str_enum(Authority))
    status: Mapped[CheckStatus] = mapped_column(str_enum(CheckStatus), default=CheckStatus.PENDING)
    reference: Mapped[str | None] = mapped_column(String(60))
    note: Mapped[str | None] = mapped_column(Text)
    checked_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    checked_at: Mapped[datetime | None] = mapped_column(DateTime)

    user: Mapped[User | None] = relationship(back_populates="compliance_checks", foreign_keys=[user_id])
    car: Mapped[Car | None] = relationship(back_populates="compliance_checks")
    checked_by: Mapped[User | None] = relationship(foreign_keys=[checked_by_id])


# --------------------------------------------------------------------------- cars
class Car(Base):
    __tablename__ = "cars"

    id: Mapped[int] = mapped_column(primary_key=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)

    make: Mapped[str] = mapped_column(String(50))
    model: Mapped[str] = mapped_column(String(50))
    year: Mapped[int] = mapped_column(Integer)
    engine_cc: Mapped[int] = mapped_column(Integer)
    transmission: Mapped[Transmission] = mapped_column(str_enum(Transmission))
    fuel_type: Mapped[FuelType] = mapped_column(str_enum(FuelType))
    fuel_average_kmpl: Mapped[float | None] = mapped_column(Float)
    seats: Mapped[int] = mapped_column(Integer, default=5)
    color: Mapped[str] = mapped_column(String(30), default="")
    registration_number: Mapped[str] = mapped_column(String(20), unique=True)

    city: Mapped[str] = mapped_column(String(60), index=True)
    address: Mapped[str] = mapped_column(String(255))
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)

    daily_rate: Mapped[int] = mapped_column(Integer)  # PKR
    description: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[CarStatus] = mapped_column(str_enum(CarStatus), default=CarStatus.PENDING, index=True)
    admin_note: Mapped[str | None] = mapped_column(Text)

    # Last known live position (updated while a trip is active).
    last_latitude: Mapped[float | None] = mapped_column(Float)
    last_longitude: Mapped[float | None] = mapped_column(Float)
    last_location_at: Mapped[datetime | None] = mapped_column(DateTime)

    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)

    host: Mapped[User] = relationship(back_populates="cars")
    photos: Mapped[list[CarPhoto]] = relationship(
        back_populates="car", cascade="all, delete-orphan", order_by="CarPhoto.id"
    )
    documents: Mapped[list[Document]] = relationship(back_populates="car", cascade="all, delete-orphan")
    compliance_checks: Mapped[list[ComplianceCheck]] = relationship(
        back_populates="car", cascade="all, delete-orphan"
    )
    blocks: Mapped[list[CarBlock]] = relationship(
        back_populates="car", cascade="all, delete-orphan", order_by="CarBlock.start_date"
    )
    bookings: Mapped[list[Booking]] = relationship(back_populates="car")
    reviews: Mapped[list[Review]] = relationship(back_populates="car", order_by="Review.created_at.desc()")

    @property
    def visible_reviews(self) -> list[Review]:
        return [r for r in self.reviews if not r.is_hidden]

    @property
    def rating_count(self) -> int:
        return len(self.visible_reviews)

    @property
    def rating_avg(self) -> float | None:
        return _average([r.car_rating for r in self.visible_reviews])

    @property
    def title(self) -> str:
        return f"{self.make} {self.model} {self.year}"

    @property
    def cover_url(self) -> str:
        return self.photos[0].url if self.photos else "/static/img/car-placeholder.svg"

    @property
    def is_listed(self) -> bool:
        return self.status == CarStatus.APPROVED

    def document(self, doc_type: DocumentType) -> Document | None:
        matches = [d for d in self.documents if d.doc_type == doc_type]
        return max(matches, key=_newest_first_key) if matches else None


class CarPhoto(Base):
    __tablename__ = "car_photos"

    id: Mapped[int] = mapped_column(primary_key=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    file_path: Mapped[str] = mapped_column(String(255))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    car: Mapped[Car] = relationship(back_populates="photos")

    @property
    def url(self) -> str:
        return f"/media/{self.file_path}"


class CarBlock(Base):
    """A date range in which the host has made the car unavailable."""

    __tablename__ = "car_blocks"

    id: Mapped[int] = mapped_column(primary_key=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    reason: Mapped[str] = mapped_column(String(120), default="")

    car: Mapped[Car] = relationship(back_populates="blocks")


# --------------------------------------------------------------------------- bookings
class Booking(Base):
    __tablename__ = "bookings"

    id: Mapped[int] = mapped_column(primary_key=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id", ondelete="RESTRICT"), index=True)
    renter_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"), index=True)

    start_date: Mapped[date] = mapped_column(Date)
    end_date: Mapped[date] = mapped_column(Date)
    days: Mapped[int] = mapped_column(Integer)

    # Price snapshot at booking time (PKR)
    daily_rate: Mapped[int] = mapped_column(Integer)
    subtotal: Mapped[int] = mapped_column(Integer)
    service_fee_percent: Mapped[float] = mapped_column(Float)
    service_fee: Mapped[int] = mapped_column(Integer)
    total_amount: Mapped[int] = mapped_column(Integer)

    pickup_address: Mapped[str] = mapped_column(String(255), default="")
    pickup_latitude: Mapped[float | None] = mapped_column(Float)
    pickup_longitude: Mapped[float | None] = mapped_column(Float)
    dropoff_address: Mapped[str] = mapped_column(String(255), default="")
    dropoff_latitude: Mapped[float | None] = mapped_column(Float)
    dropoff_longitude: Mapped[float | None] = mapped_column(Float)
    destination_name: Mapped[str] = mapped_column(String(255), default="")
    destination_latitude: Mapped[float | None] = mapped_column(Float)
    destination_longitude: Mapped[float | None] = mapped_column(Float)

    # Trip estimate snapshot
    estimated_distance_km: Mapped[float | None] = mapped_column(Float)
    estimated_fuel_litres: Mapped[float | None] = mapped_column(Float)
    estimated_fuel_cost: Mapped[int | None] = mapped_column(Integer)
    fuel_price_per_litre: Mapped[float | None] = mapped_column(Float)

    renter_note: Mapped[str] = mapped_column(Text, default="")
    host_note: Mapped[str] = mapped_column(Text, default="")

    status: Mapped[BookingStatus] = mapped_column(
        str_enum(BookingStatus), default=BookingStatus.PENDING, index=True
    )
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)
    confirmed_at: Mapped[datetime | None] = mapped_column(DateTime)
    started_at: Mapped[datetime | None] = mapped_column(DateTime)
    completed_at: Mapped[datetime | None] = mapped_column(DateTime)

    car: Mapped[Car] = relationship(back_populates="bookings")
    renter: Mapped[User] = relationship(back_populates="bookings")
    handovers: Mapped[list[HandoverLog]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", order_by="HandoverLog.uploaded_at"
    )
    disputes: Mapped[list[Dispute]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", order_by="Dispute.created_at"
    )
    location_pings: Mapped[list[LocationPing]] = relationship(
        back_populates="booking", cascade="all, delete-orphan", order_by="LocationPing.recorded_at"
    )
    review: Mapped[Review | None] = relationship(
        back_populates="booking", uselist=False, cascade="all, delete-orphan"
    )

    @property
    def host(self) -> User:
        return self.car.host

    @property
    def estimated_trip_total(self) -> int:
        return self.total_amount + (self.estimated_fuel_cost or 0)

    def handover(self, kind: HandoverKind) -> HandoverLog | None:
        return next((h for h in reversed(self.handovers) if h.kind == kind), None)

    @property
    def pickup_log(self) -> HandoverLog | None:
        return self.handover(HandoverKind.PICKUP)

    @property
    def return_log(self) -> HandoverLog | None:
        return self.handover(HandoverKind.RETURN)

    @property
    def open_dispute(self) -> Dispute | None:
        return next((d for d in self.disputes if d.status == DisputeStatus.OPEN), None)

    @property
    def contact_details_visible(self) -> bool:
        """Phone numbers are only revealed once the trip is confirmed."""
        return self.status in (BookingStatus.CONFIRMED, BookingStatus.ACTIVE, BookingStatus.COMPLETED)

    @property
    def can_be_reviewed(self) -> bool:
        return self.status == BookingStatus.COMPLETED and self.review is None

    @property
    def can_call(self) -> bool:
        return self.status in (BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.ACTIVE)


class HandoverLog(Base):
    """Mandatory timestamped walk-around video recorded at pickup and return."""

    __tablename__ = "handover_logs"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    kind: Mapped[HandoverKind] = mapped_column(str_enum(HandoverKind))
    video_path: Mapped[str] = mapped_column(String(255))
    video_sha256: Mapped[str] = mapped_column(String(64))
    video_size: Mapped[int] = mapped_column(Integer)
    odometer_km: Mapped[int | None] = mapped_column(Integer)
    fuel_level: Mapped[str] = mapped_column(String(10), default="")
    notes: Mapped[str] = mapped_column(Text, default="")
    recorded_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    client_recorded_at: Mapped[str] = mapped_column(String(40), default="")
    uploaded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    acknowledged_at: Mapped[datetime | None] = mapped_column(DateTime)

    booking: Mapped[Booking] = relationship(back_populates="handovers")
    recorded_by: Mapped[User] = relationship()


class LocationPing(Base):
    __tablename__ = "location_pings"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    latitude: Mapped[float] = mapped_column(Float)
    longitude: Mapped[float] = mapped_column(Float)
    accuracy_m: Mapped[float | None] = mapped_column(Float)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, index=True)

    booking: Mapped[Booking] = relationship(back_populates="location_pings")


class Review(Base):
    """A renter's rating of the car and its host after a completed trip (one per booking)."""

    __tablename__ = "reviews"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), unique=True)
    car_id: Mapped[int] = mapped_column(ForeignKey("cars.id", ondelete="CASCADE"), index=True)
    host_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    reviewer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    car_rating: Mapped[int] = mapped_column(Integer)   # 1-5
    host_rating: Mapped[int] = mapped_column(Integer)  # 1-5
    comment: Mapped[str] = mapped_column(Text, default="")
    is_hidden: Mapped[bool] = mapped_column(Boolean, default=False, index=True)  # admin moderation
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)

    booking: Mapped[Booking] = relationship(back_populates="review")
    car: Mapped[Car] = relationship(back_populates="reviews")
    host: Mapped[User] = relationship(back_populates="hosted_reviews", foreign_keys=[host_id])
    reviewer: Mapped[User] = relationship(foreign_keys=[reviewer_id])

    @property
    def average(self) -> float:
        return (self.car_rating + self.host_rating) / 2


class Dispute(Base):
    __tablename__ = "disputes"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    raised_by_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    category: Mapped[str] = mapped_column(String(60))
    description: Mapped[str] = mapped_column(Text)
    status: Mapped[DisputeStatus] = mapped_column(
        str_enum(DisputeStatus), default=DisputeStatus.OPEN, index=True
    )
    resolution: Mapped[str] = mapped_column(Text, default="")
    resolved_by_id: Mapped[int | None] = mapped_column(ForeignKey("users.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
    resolved_at: Mapped[datetime | None] = mapped_column(DateTime)

    booking: Mapped[Booking] = relationship(back_populates="disputes")
    raised_by: Mapped[User] = relationship(foreign_keys=[raised_by_id])
    resolved_by: Mapped[User | None] = relationship(foreign_keys=[resolved_by_id])


# --------------------------------------------------------------------------- platform
class Notification(Base):
    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"), index=True)
    message: Mapped[str] = mapped_column(String(255))
    link: Mapped[str] = mapped_column(String(255), default="")
    kind: Mapped[str] = mapped_column(String(20), default="info")  # info | call
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, index=True)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class PlatformSetting(Base):
    """Admin-editable key/value settings (fuel prices, service fee...)."""

    __tablename__ = "platform_settings"

    key: Mapped[str] = mapped_column(String(60), primary_key=True)
    value: Mapped[str] = mapped_column(String(255))
    updated_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, onupdate=utcnow)


# --------------------------------------------------------------------------- chat
class ChatPayment(Base):
    """Dummy (simulated) payment by the renter that unlocks the booking chat. No real money moves."""

    __tablename__ = "chat_payments"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), unique=True)
    payer_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="RESTRICT"))
    amount: Mapped[int] = mapped_column(Integer)
    reference: Mapped[str] = mapped_column(String(24))
    paid_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)


class ChatMessage(Base):
    __tablename__ = "chat_messages"

    id: Mapped[int] = mapped_column(primary_key=True)
    booking_id: Mapped[int] = mapped_column(ForeignKey("bookings.id", ondelete="CASCADE"), index=True)
    sender_id: Mapped[int] = mapped_column(ForeignKey("users.id", ondelete="CASCADE"))
    body: Mapped[str] = mapped_column(String(1000))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow)
