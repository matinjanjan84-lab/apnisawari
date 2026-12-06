"""Booking pages and lifecycle actions, plus the renter dashboard."""
from collections import defaultdict

from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import DISPUTE_CATEGORIES, FUEL_LEVELS
from app.database import get_db
from app.dependencies import require_renter, require_user
from app.flash import flash
from app.forms import BookingForm, parse_int
from app.models import Booking, BookingStatus, HandoverKind, User
from app.routers.cars import get_visible_car, render_detail
from app.services import bookings as booking_service
from app.services import platform_settings, storage
from app.services import reviews as review_service
from app.services.bookings import BookingError, BookingRequest
from app.templating import templates

router = APIRouter()


def _back(booking: Booking) -> RedirectResponse:
    return RedirectResponse(f"/bookings/{booking.id}", status_code=303)


async def _form_text(request: Request, key: str, max_len: int = 1000) -> str:
    value = (await request.form()).get(key, "")
    return value.strip()[:max_len] if isinstance(value, str) else ""


# --------------------------------------------------------------------------- create
@router.post("/cars/{car_id}/book")
async def create_booking(
    request: Request, car_id: int, renter: User = Depends(require_renter), db: Session = Depends(get_db)
):
    car = get_visible_car(db, car_id, renter)
    data = await request.form()
    form = BookingForm.from_form(data)
    values = {k: v for k, v in data.items() if isinstance(v, str) and k != "csrf_token"}

    errors = form.validate()
    if errors:
        return render_detail(request, db, car, renter, values, next(iter(errors.values())), 400)

    req = BookingRequest(**{k: getattr(form, k) for k in BookingRequest.__dataclass_fields__})
    try:
        booking = booking_service.create(db, car, renter, req, platform_settings.get_config(db))
    except BookingError as exc:
        db.rollback()
        return render_detail(request, db, car, renter, values, str(exc), 400)
    db.commit()
    flash(request, "Booking request sent! The host will confirm shortly.")
    return _back(booking)


# --------------------------------------------------------------------------- detail
@router.get("/bookings/{booking_id}")
def booking_detail(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    return templates.TemplateResponse(
        request,
        "bookings/detail.html",
        {
            "booking": booking,
            "car": booking.car,
            "role": booking_service.party_role(booking, user),
            "fuel_levels": FUEL_LEVELS,
            "dispute_categories": DISPUTE_CATEGORIES,
            "max_video_mb": settings.max_video_mb,
        },
    )


# --------------------------------------------------------------------------- simple transitions
async def _run_action(request: Request, booking: Booking, db: Session, action, success: str):
    try:
        action()
    except BookingError as exc:
        db.rollback()
        flash(request, str(exc), "danger")
        return _back(booking)
    db.commit()
    flash(request, success)
    return _back(booking)


@router.post("/bookings/{booking_id}/confirm")
async def confirm(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    return await _run_action(
        request, booking, db, lambda: booking_service.confirm(db, booking, user),
        "Booking confirmed. Record the handover video when you meet the renter.",
    )


@router.post("/bookings/{booking_id}/reject")
async def reject(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    reason = await _form_text(request, "reason", 500)
    return await _run_action(
        request, booking, db, lambda: booking_service.reject(db, booking, user, reason), "Booking declined."
    )


@router.post("/bookings/{booking_id}/cancel")
async def cancel(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    reason = await _form_text(request, "reason", 500)
    return await _run_action(
        request, booking, db, lambda: booking_service.cancel(db, booking, user, reason), "Booking cancelled."
    )


@router.post("/bookings/{booking_id}/start")
async def start_trip(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    return await _run_action(
        request, booking, db, lambda: booking_service.start_trip(db, booking, user),
        "Handover accepted - your trip has started. Drive safe!",
    )


@router.post("/bookings/{booking_id}/complete")
async def complete_trip(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    return await _run_action(
        request, booking, db, lambda: booking_service.complete_trip(db, booking, user), "Trip completed."
    )


# --------------------------------------------------------------------------- handover video
@router.post("/bookings/{booking_id}/handover/{kind}")
async def upload_handover(
    request: Request, booking_id: int, kind: HandoverKind,
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    booking = booking_service.get_for_user(db, booking_id, user)
    data = await request.form()
    video = data.get("video")
    if not storage.has_file(video):
        flash(request, "Please record or attach the walk-around video.", "danger")
        return _back(booking)

    fuel_level = str(data.get("fuel_level", ""))
    if fuel_level not in FUEL_LEVELS:
        fuel_level = ""
    odometer = parse_int(str(data.get("odometer_km", "")))
    if odometer is not None and not 0 <= odometer <= 2_000_000:
        odometer = None

    try:
        stored = await storage.save_upload(
            video, storage.HANDOVER_DIR, storage.VIDEO_EXTENSIONS, settings.max_video_mb
        )
    except storage.UploadError as exc:
        flash(request, str(exc), "danger")
        return _back(booking)

    try:
        booking_service.record_handover(
            db, booking, user, kind, stored, odometer, fuel_level,
            str(data.get("notes", "")).strip()[:1000], str(data.get("client_recorded_at", "")),
        )
    except BookingError as exc:
        db.rollback()
        storage.delete_file(stored.rel_path)
        flash(request, str(exc), "danger")
        return _back(booking)

    db.commit()
    flash(request, f"{kind.label} condition video saved (SHA-256 {stored.sha256[:12]}…).")
    return _back(booking)


# --------------------------------------------------------------------------- disputes
@router.post("/bookings/{booking_id}/dispute")
async def raise_dispute(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    data = await request.form()
    category = str(data.get("category", ""))
    description = str(data.get("description", "")).strip()[:3000]
    if category not in DISPUTE_CATEGORIES or len(description) < 15:
        flash(request, "Choose a category and describe the issue (at least 15 characters).", "danger")
        return _back(booking)
    return await _run_action(
        request, booking, db,
        lambda: booking_service.raise_dispute(db, booking, user, category, description),
        "Dispute submitted. Our team will review the handover videos and get back to you.",
    )


# --------------------------------------------------------------------------- reviews
@router.post("/bookings/{booking_id}/review")
async def submit_review(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = booking_service.get_for_user(db, booking_id, user)
    data = await request.form()
    car_rating = parse_int(str(data.get("car_rating", "")))
    host_rating = parse_int(str(data.get("host_rating", "")))
    comment = str(data.get("comment", ""))
    return await _run_action(
        request, booking, db,
        lambda: review_service.create(db, booking, user, car_rating, host_rating, comment),
        "Thanks! Your review has been posted.",
    )


# --------------------------------------------------------------------------- renter dashboard
@router.get("/renter/dashboard")
def renter_dashboard(request: Request, renter: User = Depends(require_renter), db: Session = Depends(get_db)):
    bookings = db.query(Booking).filter(Booking.renter_id == renter.id).order_by(Booking.start_date.desc()).all()
    by_status: dict[BookingStatus, list[Booking]] = defaultdict(list)
    for b in bookings:
        by_status[b.status].append(b)
    completed = by_status[BookingStatus.COMPLETED]
    return templates.TemplateResponse(
        request,
        "renter/dashboard.html",
        {
            "active": by_status[BookingStatus.ACTIVE],
            "upcoming": sorted(
                by_status[BookingStatus.CONFIRMED] + by_status[BookingStatus.PENDING], key=lambda b: b.start_date
            ),
            "history": [b for b in bookings if b.status not in (BookingStatus.ACTIVE, BookingStatus.CONFIRMED, BookingStatus.PENDING)],
            "stats": {
                "trips": len(completed),
                "days": sum(b.days for b in completed),
                "spent": sum(b.total_amount for b in completed),
                "upcoming": len(by_status[BookingStatus.CONFIRMED]),
            },
        },
    )
