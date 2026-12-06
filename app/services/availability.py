"""Car availability: host blocks + confirmed/active bookings occupy dates (inclusive)."""
from dataclasses import dataclass
from datetime import date

from sqlalchemy import and_, select
from sqlalchemy.orm import Session

from app.models import Booking, BookingStatus, Car, CarBlock

# Pending requests do not hold dates; the host confirming one auto-declines overlaps.
BLOCKING_STATUSES = (BookingStatus.CONFIRMED, BookingStatus.ACTIVE)


@dataclass(frozen=True)
class BusyRange:
    start: date
    end: date
    reason: str


def _overlaps(start_col, end_col, start: date, end: date):
    return and_(start_col <= end, end_col >= start)


def busy_car_ids(start: date, end: date):
    """Selectable of car ids that are unavailable at any point in [start, end]."""
    booked = select(Booking.car_id).where(
        Booking.status.in_(BLOCKING_STATUSES),
        _overlaps(Booking.start_date, Booking.end_date, start, end),
    )
    blocked = select(CarBlock.car_id).where(_overlaps(CarBlock.start_date, CarBlock.end_date, start, end))
    busy = booked.union(blocked).subquery()
    return select(busy.c.car_id)


def is_available(db: Session, car_id: int, start: date, end: date, exclude_booking_id: int | None = None) -> bool:
    booking_q = db.query(Booking.id).filter(
        Booking.car_id == car_id,
        Booking.status.in_(BLOCKING_STATUSES),
        _overlaps(Booking.start_date, Booking.end_date, start, end),
    )
    if exclude_booking_id is not None:
        booking_q = booking_q.filter(Booking.id != exclude_booking_id)
    if db.query(booking_q.exists()).scalar():
        return False
    block_q = db.query(CarBlock.id).filter(
        CarBlock.car_id == car_id, _overlaps(CarBlock.start_date, CarBlock.end_date, start, end)
    )
    return not db.query(block_q.exists()).scalar()


def busy_ranges(db: Session, car: Car, from_date: date) -> list[BusyRange]:
    ranges = [
        BusyRange(b.start_date, b.end_date, "Booked")
        for b in db.query(Booking).filter(
            Booking.car_id == car.id, Booking.status.in_(BLOCKING_STATUSES), Booking.end_date >= from_date
        )
    ]
    ranges += [
        BusyRange(b.start_date, b.end_date, b.reason or "Unavailable")
        for b in car.blocks
        if b.end_date >= from_date
    ]
    return sorted(ranges, key=lambda r: r.start)
