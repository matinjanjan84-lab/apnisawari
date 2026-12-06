"""Booking lifecycle: request -> confirm -> handover -> active trip -> return -> completed.

All state changes go through this module so the rules live in one place.
Functions raise ``BookingError`` with a user-facing message; callers commit.
"""
from dataclasses import dataclass
from datetime import date

from fastapi import HTTPException
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import local_today
from app.errors import PermissionDenied
from app.models import (
    Booking, BookingStatus, Car, CarStatus, Dispute, HandoverKind, HandoverLog, User, utcnow,
)
from app.services import availability, pricing
from app.services.notifications import notify, notify_admins
from app.services.platform_settings import PlatformConfig
from app.services.storage import StoredFile
from app.services.verification import license_valid_on


class BookingError(ValueError):
    pass


_TRANSITIONS: dict[BookingStatus, set[BookingStatus]] = {
    BookingStatus.PENDING: {BookingStatus.CONFIRMED, BookingStatus.REJECTED, BookingStatus.CANCELLED},
    BookingStatus.CONFIRMED: {BookingStatus.ACTIVE, BookingStatus.CANCELLED},
    BookingStatus.ACTIVE: {BookingStatus.COMPLETED},
}


def _move(booking: Booking, new_status: BookingStatus) -> None:
    if new_status not in _TRANSITIONS.get(booking.status, set()):
        raise BookingError(f"A {booking.status.label.lower()} booking cannot be {new_status.label.lower()}.")
    booking.status = new_status


def _link(booking: Booking) -> str:
    return f"/bookings/{booking.id}"


# --------------------------------------------------------------------------- access
def get_for_user(db: Session, booking_id: int, user: User) -> Booking:
    booking = db.get(Booking, booking_id)
    if booking is None:
        raise HTTPException(404, "Booking not found.")
    if not (user.is_admin or booking.renter_id == user.id or booking.car.host_id == user.id):
        raise PermissionDenied("This booking does not belong to you.")
    return booking


def party_role(booking: Booking, user: User) -> str:
    if booking.renter_id == user.id:
        return "renter"
    if booking.car.host_id == user.id:
        return "host"
    return "admin"


def _require_host(booking: Booking, user: User) -> None:
    if booking.car.host_id != user.id:
        raise PermissionDenied("Only the car's host can do this.")


def _require_renter(booking: Booking, user: User) -> None:
    if booking.renter_id != user.id:
        raise PermissionDenied("Only the renter can do this.")


# --------------------------------------------------------------------------- request
@dataclass
class BookingRequest:
    start_date: date
    end_date: date
    pickup_address: str = ""
    pickup_latitude: float | None = None
    pickup_longitude: float | None = None
    dropoff_address: str = ""
    dropoff_latitude: float | None = None
    dropoff_longitude: float | None = None
    destination_name: str = ""
    destination_latitude: float | None = None
    destination_longitude: float | None = None
    distance_km: float | None = None
    renter_note: str = ""


def validate_dates(start: date, end: date) -> None:
    if start < local_today():
        raise BookingError("Pickup date cannot be in the past.")
    if end < start:
        raise BookingError("Return date must be on or after the pickup date.")
    if pricing.rental_days(start, end) > settings.max_rental_days:
        raise BookingError(f"Bookings are limited to {settings.max_rental_days} days.")


def create(db: Session, car: Car, renter: User, req: BookingRequest, config: PlatformConfig) -> Booking:
    if not renter.is_renter:
        raise BookingError("Only renter accounts can book cars.")
    if not renter.is_verified:
        raise BookingError("Please complete identity & licence verification before booking.")
    if car.status != CarStatus.APPROVED or not car.host.is_active:
        raise BookingError("This car is not available for booking.")
    validate_dates(req.start_date, req.end_date)
    if not license_valid_on(renter, req.end_date):
        raise BookingError("Your driving licence expires before the trip ends.")
    if not availability.is_available(db, car.id, req.start_date, req.end_date):
        raise BookingError("The car is not available on the selected dates.")
    duplicate = db.query(Booking.id).filter(
        Booking.car_id == car.id, Booking.renter_id == renter.id, Booking.status == BookingStatus.PENDING,
        Booking.start_date <= req.end_date, Booking.end_date >= req.start_date,
    ).first()
    if duplicate:
        raise BookingError("You already have a pending request for this car on these dates.")

    quote = pricing.rental_quote(car.daily_rate, req.start_date, req.end_date, config.service_fee_percent)
    booking = Booking(
        car_id=car.id,
        renter_id=renter.id,
        start_date=req.start_date,
        end_date=req.end_date,
        days=quote.days,
        daily_rate=quote.daily_rate,
        subtotal=quote.subtotal,
        service_fee_percent=quote.service_fee_percent,
        service_fee=quote.service_fee,
        total_amount=quote.total,
        pickup_address=req.pickup_address or car.address,
        pickup_latitude=req.pickup_latitude if req.pickup_latitude is not None else car.latitude,
        pickup_longitude=req.pickup_longitude if req.pickup_longitude is not None else car.longitude,
        dropoff_address=req.dropoff_address or req.pickup_address or car.address,
        dropoff_latitude=req.dropoff_latitude,
        dropoff_longitude=req.dropoff_longitude,
        destination_name=req.destination_name,
        destination_latitude=req.destination_latitude,
        destination_longitude=req.destination_longitude,
        renter_note=req.renter_note,
    )
    if req.distance_km:
        kmpl = pricing.effective_kmpl(car.engine_cc, car.fuel_type, car.fuel_average_kmpl)
        fuel = pricing.fuel_estimate(req.distance_km, kmpl, car.fuel_type, config.fuel_price(car.fuel_type))
        booking.estimated_distance_km = fuel.distance_km
        booking.estimated_fuel_litres = fuel.litres
        booking.estimated_fuel_cost = fuel.cost
        booking.fuel_price_per_litre = fuel.price_per_litre

    db.add(booking)
    db.flush()
    notify(db, car.host_id, f"New booking request from {renter.first_name} for your {car.title}.", _link(booking))
    return booking


# --------------------------------------------------------------------------- host decisions
def confirm(db: Session, booking: Booking, host: User) -> list[Booking]:
    """Confirm a request; overlapping pending requests are auto-declined and returned."""
    _require_host(booking, host)
    if not availability.is_available(db, booking.car_id, booking.start_date, booking.end_date, booking.id):
        raise BookingError("These dates are no longer available.")
    _move(booking, BookingStatus.CONFIRMED)
    booking.confirmed_at = utcnow()
    notify(db, booking.renter_id, f"Your booking for {booking.car.title} is confirmed!", _link(booking))

    overlapping = db.query(Booking).filter(
        Booking.id != booking.id,
        Booking.car_id == booking.car_id,
        Booking.status == BookingStatus.PENDING,
        Booking.start_date <= booking.end_date,
        Booking.end_date >= booking.start_date,
    ).all()
    for other in overlapping:
        other.status = BookingStatus.REJECTED
        other.host_note = "Dates were booked by another renter."
        notify(db, other.renter_id, f"Your request for {other.car.title} was declined (dates taken).", _link(other))
    return overlapping


def reject(db: Session, booking: Booking, host: User, reason: str) -> None:
    _require_host(booking, host)
    _move(booking, BookingStatus.REJECTED)
    booking.host_note = reason
    notify(db, booking.renter_id, f"Your booking request for {booking.car.title} was declined.", _link(booking))


def cancel(db: Session, booking: Booking, user: User, reason: str) -> None:
    role = party_role(booking, user)
    if role == "admin":
        raise PermissionDenied("Only the renter or host can cancel.")
    if booking.status == BookingStatus.CONFIRMED and booking.pickup_log is not None:
        raise BookingError("The handover has already been recorded; the trip cannot be cancelled now.")
    _move(booking, BookingStatus.CANCELLED)
    note = f"Cancelled by {role}" + (f": {reason}" if reason else "")
    booking.host_note = note
    other = booking.car.host_id if role == "renter" else booking.renter_id
    notify(db, other, f"Booking #{booking.id} for {booking.car.title} was cancelled by the {role}.", _link(booking))


# --------------------------------------------------------------------------- handover & trip
def record_handover(
    db: Session, booking: Booking, host: User, kind: HandoverKind, video: StoredFile,
    odometer_km: int | None, fuel_level: str, notes: str, client_recorded_at: str,
) -> HandoverLog:
    _require_host(booking, host)
    if kind == HandoverKind.PICKUP and booking.status != BookingStatus.CONFIRMED:
        raise BookingError("The pickup video can only be recorded for a confirmed booking.")
    if kind == HandoverKind.RETURN and booking.status != BookingStatus.ACTIVE:
        raise BookingError("The return video can only be recorded during an active trip.")
    if kind == HandoverKind.PICKUP and booking.pickup_log and booking.pickup_log.acknowledged_at:
        raise BookingError("The renter has already accepted the pickup video.")

    log = HandoverLog(
        booking_id=booking.id, kind=kind, video_path=video.rel_path, video_sha256=video.sha256,
        video_size=video.size, odometer_km=odometer_km, fuel_level=fuel_level, notes=notes,
        recorded_by_id=host.id, client_recorded_at=client_recorded_at[:40],
    )
    db.add(log)
    booking.handovers.append(log)
    if kind == HandoverKind.PICKUP:
        notify(db, booking.renter_id, "The host uploaded the pickup condition video. Review it to start your trip.", _link(booking))
    return log


def start_trip(db: Session, booking: Booking, renter: User) -> None:
    _require_renter(booking, renter)
    if booking.pickup_log is None:
        raise BookingError("The host must record the mandatory handover video before the trip can start.")
    if local_today() < booking.start_date:
        raise BookingError(f"The trip can start on or after {booking.start_date:%d %b %Y}.")
    _move(booking, BookingStatus.ACTIVE)
    now = utcnow()
    booking.pickup_log.acknowledged_at = now
    booking.started_at = now
    car = booking.car
    car.last_latitude = car.last_longitude = car.last_location_at = None  # forget the previous trip's position
    notify(db, booking.car.host_id, f"{renter.first_name} accepted the handover - trip #{booking.id} is now active.", _link(booking))


def complete_trip(db: Session, booking: Booking, host: User) -> None:
    _require_host(booking, host)
    if booking.return_log is None:
        raise BookingError("Record the return condition video before completing the trip.")
    _move(booking, BookingStatus.COMPLETED)
    booking.completed_at = utcnow()
    notify(db, booking.renter_id, f"Trip #{booking.id} has been completed. Thank you for riding with ApniSawari!", _link(booking))


# --------------------------------------------------------------------------- disputes
def raise_dispute(db: Session, booking: Booking, user: User, category: str, description: str) -> Dispute:
    role = party_role(booking, user)
    if role == "admin":
        raise PermissionDenied("Only the renter or host can raise a dispute.")
    if booking.status not in (BookingStatus.ACTIVE, BookingStatus.COMPLETED):
        raise BookingError("Disputes can only be raised for active or completed trips.")
    if booking.open_dispute:
        raise BookingError("There is already an open dispute for this booking.")
    dispute = Dispute(booking_id=booking.id, raised_by_id=user.id, category=category, description=description)
    db.add(dispute)
    booking.disputes.append(dispute)
    other = booking.car.host_id if role == "renter" else booking.renter_id
    notify(db, other, f"A dispute ({category}) was raised on booking #{booking.id}.", _link(booking))
    notify_admins(db, f"New dispute on booking #{booking.id}: {category}", "/admin/disputes")
    return dispute
