"""JSON endpoints used by page scripts: estimator, live tracking, notifications."""
from datetime import timedelta

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.constants import local_today
from app.database import get_db
from app.dependencies import require_admin, require_host, require_user
from app.errors import PermissionDenied
from app.forms import parse_date
from app.models import (
    Booking, BookingStatus, Car, FuelType, LocationPing, Notification, User, utcnow,
)
from app.services import bookings as booking_service
from app.services import platform_settings, pricing

router = APIRouter(prefix="/api")

_MIN_PING_INTERVAL = timedelta(seconds=5)


# --------------------------------------------------------------------------- estimator
@router.get("/estimate")
def estimate(
    db: Session = Depends(get_db),
    car_id: int | None = None,
    engine_cc: int | None = Query(None, ge=600, le=8000),
    fuel_type: FuelType = FuelType.PETROL,
    kmpl: float | None = Query(None, gt=0, le=60),
    distance_km: float | None = Query(None, ge=0, le=5000),
    from_lat: float | None = None,
    from_lng: float | None = None,
    to_lat: float | None = None,
    to_lng: float | None = None,
    round_trip: bool = False,
    local_km_per_day: float = Query(0, ge=0, le=1000),
    start_date: str = "",
    end_date: str = "",
):
    """Estimate fuel + rental cost. Uses a listed car's specs when car_id is given."""
    config = platform_settings.get_config(db)
    rental = None
    if car_id is not None:
        car = db.get(Car, car_id)
        if car is None:
            raise HTTPException(404, "Car not found")
        engine_cc, fuel_type, declared_kmpl = car.engine_cc, car.fuel_type, car.fuel_average_kmpl
        start, end = parse_date(start_date), parse_date(end_date)
        if start and end and end >= start:
            rental = pricing.rental_quote(car.daily_rate, start, end, config.service_fee_percent)
    else:
        declared_kmpl = kmpl
        engine_cc = engine_cc or 1300

    distance_source = "route"
    if distance_km is None:
        if None in (from_lat, from_lng, to_lat, to_lng):
            distance_km, distance_source = 0.0, "none"
        else:
            distance_km = pricing.road_distance_km(from_lat, from_lng, to_lat, to_lng)
            distance_source = "approximate"

    days = rental.days if rental else 1
    total_km = pricing.trip_distance_km(distance_km, round_trip, local_km_per_day, days)
    kmpl_used = pricing.effective_kmpl(engine_cc, fuel_type, declared_kmpl)
    fuel = pricing.fuel_estimate(total_km, kmpl_used, fuel_type, config.fuel_price(fuel_type))
    result = pricing.trip_estimate(rental, fuel).as_dict()
    result.update(
        one_way_km=round(distance_km, 1),
        distance_source=distance_source,
        kmpl_is_estimated=not declared_kmpl,
        fuel_type_label=fuel_type.label,
    )
    return result


# --------------------------------------------------------------------------- live tracking
class LocationIn(BaseModel):
    lat: float = Field(ge=-90, le=90)
    lng: float = Field(ge=-180, le=180)
    accuracy: float | None = Field(None, ge=0, le=100000)


def _ping_dict(p: LocationPing) -> dict:
    return {"lat": p.latitude, "lng": p.longitude, "accuracy": p.accuracy_m, "at": p.recorded_at.isoformat() + "Z"}


@router.post("/bookings/{booking_id}/location")
def push_location(
    booking_id: int, payload: LocationIn, user: User = Depends(require_user), db: Session = Depends(get_db)
):
    booking = booking_service.get_for_user(db, booking_id, user)
    if booking.renter_id != user.id:
        raise PermissionDenied("Only the renter's device shares the trip location.")
    if booking.status != BookingStatus.ACTIVE:
        raise HTTPException(409, "Location sharing is only available during an active trip.")

    car = booking.car
    now = utcnow()
    if car.last_location_at and now - car.last_location_at < _MIN_PING_INTERVAL:
        return {"stored": False}
    db.add(LocationPing(booking_id=booking.id, latitude=payload.lat, longitude=payload.lng, accuracy_m=payload.accuracy))
    car.last_latitude, car.last_longitude, car.last_location_at = payload.lat, payload.lng, now
    db.commit()
    return {"stored": True}


@router.get("/bookings/{booking_id}/location")
def get_location(booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    pings = (
        db.query(LocationPing)
        .filter(LocationPing.booking_id == booking.id)
        .order_by(LocationPing.recorded_at.desc())
        .limit(200)
        .all()
    )
    pings.reverse()
    return {
        "status": booking.status.value,
        "latest": _ping_dict(pings[-1]) if pings else None,
        "track": [[p.latitude, p.longitude] for p in pings],
    }


def _trip_dict(b: Booking) -> dict:
    car = b.car
    return {
        "booking_id": b.id,
        "car": car.title,
        "registration": car.registration_number,
        "renter": b.renter.full_name,
        "host": car.host.full_name,
        "lat": car.last_latitude,
        "lng": car.last_longitude,
        "at": car.last_location_at.isoformat() + "Z" if car.last_location_at else None,
        "return_date": b.end_date.isoformat(),
        "overdue": b.end_date < local_today(),
    }


@router.get("/host/fleet")
def host_fleet(host: User = Depends(require_host), db: Session = Depends(get_db)):
    trips = (
        db.query(Booking).join(Car)
        .filter(Car.host_id == host.id, Booking.status == BookingStatus.ACTIVE)
        .all()
    )
    return {"trips": [_trip_dict(b) for b in trips]}


@router.get("/admin/active-trips")
def admin_active_trips(_: User = Depends(require_admin), db: Session = Depends(get_db)):
    trips = db.query(Booking).filter(Booking.status == BookingStatus.ACTIVE).all()
    return {"trips": [_trip_dict(b) for b in trips]}


# --------------------------------------------------------------------------- notifications
@router.get("/notifications/summary")
def notification_summary(user: User = Depends(require_user), db: Session = Depends(get_db)):
    unread = db.query(Notification).filter(Notification.user_id == user.id, Notification.is_read.is_(False))
    latest = unread.order_by(Notification.id.desc()).first()
    return {
        "unread": unread.count(),
        "latest": {
            "id": latest.id, "message": latest.message, "kind": latest.kind,
            "url": f"/account/notifications/{latest.id}",
        } if latest else None,
    }
