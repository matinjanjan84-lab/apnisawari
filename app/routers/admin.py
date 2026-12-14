"""Admin panel: verifications, listings, bookings, live trips, disputes, settings."""
from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy import func, or_
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_admin
from app.flash import flash
from app.forms import parse_float, parse_int
from app.models import (
    ChatPayment,
    Booking, BookingStatus, Car, CarStatus, CheckStatus, ComplianceCheck, Dispute, DisputeStatus,
    Review, Role, User, VerificationStatus, utcnow,
)
from app.services import platform_settings, verification
from app.services.notifications import notify
from app.templating import templates

router = APIRouter(prefix="/admin")

PAGE_SIZE = 25


async def _field(request: Request, key: str, max_len: int = 1000) -> str:
    value = (await request.form()).get(key, "")
    return value.strip()[:max_len] if isinstance(value, str) else ""


def _get(db: Session, model, obj_id: int):
    obj = db.get(model, obj_id)
    if obj is None:
        raise HTTPException(404, f"{model.__name__} not found.")
    return obj


# --------------------------------------------------------------------------- overview
@router.get("")
def overview(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    count = lambda q: q.count()  # noqa: E731
    completed = db.query(Booking).filter(Booking.status == BookingStatus.COMPLETED)
    stats = {
        "users": count(db.query(User).filter(User.role != Role.ADMIN)),
        "hosts": count(db.query(User).filter(User.role == Role.HOST)),
        "renters": count(db.query(User).filter(User.role == Role.RENTER)),
        "pending_users": count(db.query(User).filter(User.verification_status == VerificationStatus.PENDING)),
        "live_cars": count(db.query(Car).filter(Car.status == CarStatus.APPROVED)),
        "pending_cars": count(db.query(Car).filter(Car.status == CarStatus.PENDING)),
        "active_trips": count(db.query(Booking).filter(Booking.status == BookingStatus.ACTIVE)),
        "pending_bookings": count(db.query(Booking).filter(Booking.status == BookingStatus.PENDING)),
        "open_disputes": count(db.query(Dispute).filter(Dispute.status == DisputeStatus.OPEN)),
        "completed_trips": completed.count(),
        "gmv": db.query(func.coalesce(func.sum(Booking.total_amount), 0)).filter(Booking.status == BookingStatus.COMPLETED).scalar(),
        "revenue": db.query(func.coalesce(func.sum(Booking.service_fee), 0)).filter(Booking.status == BookingStatus.COMPLETED).scalar(),
        "chat_revenue": db.query(func.coalesce(func.sum(ChatPayment.amount), 0)).scalar(),
    }
    by_city = (
        db.query(Car.city, func.count(Car.id))
        .filter(Car.status == CarStatus.APPROVED)
        .group_by(Car.city)
        .order_by(func.count(Car.id).desc())
        .all()
    )
    return templates.TemplateResponse(
        request,
        "admin/dashboard.html",
        {
            "stats": stats,
            "by_city": by_city,
            "recent_bookings": db.query(Booking).order_by(Booking.created_at.desc()).limit(8).all(),
            "pending_users": db.query(User).filter(User.verification_status == VerificationStatus.PENDING).order_by(User.created_at).limit(5).all(),
            "pending_cars": db.query(Car).filter(Car.status == CarStatus.PENDING).order_by(Car.created_at).limit(5).all(),
        },
    )


# --------------------------------------------------------------------------- users
@router.get("/users")
def users(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    params = request.query_params
    status, role, q = params.get("status", ""), params.get("role", ""), params.get("q", "").strip()
    page = max(parse_int(params.get("page", "1")) or 1, 1)
    query = db.query(User).filter(User.role != Role.ADMIN)
    if status in {s.value for s in VerificationStatus}:
        query = query.filter(User.verification_status == VerificationStatus(status))
    if role in (Role.HOST.value, Role.RENTER.value):
        query = query.filter(User.role == Role(role))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(User.full_name.ilike(like), User.email.ilike(like), User.cnic_number.ilike(like), User.phone.ilike(like)))
    total = query.count()
    items = query.order_by(User.created_at.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    return templates.TemplateResponse(
        request, "admin/users.html",
        {"items": items, "total": total, "page": page, "pages": max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
         "filters": {"status": status, "role": role, "q": q}},
    )


@router.get("/users/{user_id}")
def user_detail(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get(db, User, user_id)
    checks = sorted(user.compliance_checks, key=lambda c: c.id, reverse=True)
    return templates.TemplateResponse(
        request, "admin/user_detail.html",
        {
            "user": user,
            "auto_checks": verification.identity_auto_checks(user),
            "latest": verification.latest_checks(user.compliance_checks, verification.PERSON_AUTHORITIES),
            "checks": checks,
            "cars": user.cars,
            "bookings": db.query(Booking).filter(Booking.renter_id == user.id).order_by(Booking.created_at.desc()).limit(10).all(),
        },
    )


@router.post("/users/{user_id}/run-checks")
def run_user_checks(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get(db, User, user_id)
    if not user.cnic_number:
        flash(request, "The user has not submitted a CNIC yet.", "warning")
    else:
        verification.run_person_checks(db, user, admin)
        db.commit()
        flash(request, "Police and Traffic record checks completed.")
    return RedirectResponse(f"/admin/users/{user.id}", status_code=303)


@router.post("/checks/{check_id}/override")
async def override_check(request: Request, check_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    """Record the outcome of a manual check (e.g. done in person or on a government portal)."""
    check = _get(db, ComplianceCheck, check_id)
    data = await request.form()
    status = str(data.get("status", ""))
    if status not in (CheckStatus.CLEAR.value, CheckStatus.FLAGGED.value):
        raise HTTPException(400, "Invalid status.")
    db.add(ComplianceCheck(
        user_id=check.user_id, car_id=check.car_id, authority=check.authority, status=CheckStatus(status),
        reference=str(data.get("reference", "")).strip()[:60] or check.reference,
        note=f"Manual review: {str(data.get('note', '')).strip()[:500]}",
        checked_by_id=admin.id, checked_at=utcnow(),
    ))
    db.commit()
    flash(request, f"{check.authority.label} marked {status}.")
    target = f"/admin/users/{check.user_id}" if check.user_id else f"/admin/cars/{check.car_id}"
    return RedirectResponse(target, status_code=303)


@router.post("/users/{user_id}/approve")
def approve_user(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get(db, User, user_id)
    if not verification.all_passed(verification.identity_auto_checks(user)):
        flash(request, "Automated document checks have not all passed.", "danger")
    elif not verification.checks_clear(user.compliance_checks, verification.PERSON_AUTHORITIES):
        flash(request, "Police and Traffic checks must be clear before approval.", "danger")
    else:
        user.verification_status = VerificationStatus.VERIFIED
        user.verified_at = utcnow()
        user.verification_note = None
        notify(db, user.id, "Your identity is verified! You can now " + ("list cars." if user.is_host else "book cars."), "/dashboard")
        db.commit()
        flash(request, f"{user.full_name} is now verified.")
    return RedirectResponse(f"/admin/users/{user.id}", status_code=303)


@router.post("/users/{user_id}/reject")
async def reject_user(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get(db, User, user_id)
    note = await _field(request, "note") or "Documents could not be verified."
    user.verification_status = VerificationStatus.REJECTED
    user.verification_note = note
    notify(db, user.id, f"Verification rejected: {note}", "/account/verification")
    db.commit()
    flash(request, "Verification rejected.", "info")
    return RedirectResponse(f"/admin/users/{user.id}", status_code=303)


@router.post("/users/{user_id}/toggle-active")
def toggle_user(request: Request, user_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    user = _get(db, User, user_id)
    if user.is_admin:
        raise HTTPException(400, "Admins cannot be suspended here.")
    user.is_active = not user.is_active
    db.commit()
    flash(request, f"{user.full_name} {'reactivated' if user.is_active else 'suspended'}.", "info")
    return RedirectResponse(f"/admin/users/{user.id}", status_code=303)


# --------------------------------------------------------------------------- cars
@router.get("/cars")
def cars(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    status, q = request.query_params.get("status", ""), request.query_params.get("q", "").strip()
    query = db.query(Car)
    if status in {s.value for s in CarStatus}:
        query = query.filter(Car.status == CarStatus(status))
    if q:
        like = f"%{q}%"
        query = query.filter(or_(Car.make.ilike(like), Car.model.ilike(like), Car.registration_number.ilike(like)))
    items = query.order_by(Car.created_at.desc()).limit(200).all()
    return templates.TemplateResponse(request, "admin/cars.html", {"items": items, "filters": {"status": status, "q": q}})


@router.get("/cars/{car_id}")
def car_detail(request: Request, car_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    car = _get(db, Car, car_id)
    return templates.TemplateResponse(
        request, "admin/car_detail.html",
        {
            "car": car,
            "auto_checks": verification.vehicle_auto_checks(car),
            "latest": verification.latest_checks(car.compliance_checks, verification.VEHICLE_AUTHORITIES),
            "checks": sorted(car.compliance_checks, key=lambda c: c.id, reverse=True),
            "bookings": db.query(Booking).filter(Booking.car_id == car.id).order_by(Booking.created_at.desc()).limit(10).all(),
        },
    )


@router.post("/cars/{car_id}/run-checks")
def run_car_checks(request: Request, car_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    car = _get(db, Car, car_id)
    verification.run_vehicle_checks(db, car, admin)
    db.commit()
    flash(request, "Excise and Police vehicle checks completed.")
    return RedirectResponse(f"/admin/cars/{car.id}", status_code=303)


@router.post("/cars/{car_id}/approve")
def approve_car(request: Request, car_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    car = _get(db, Car, car_id)
    if not verification.all_passed(verification.vehicle_auto_checks(car)):
        flash(request, "Automated listing checks have not all passed.", "danger")
    elif not verification.checks_clear(car.compliance_checks, verification.VEHICLE_AUTHORITIES):
        flash(request, "Excise and Police vehicle checks must be clear before approval.", "danger")
    else:
        car.status = CarStatus.APPROVED
        car.admin_note = None
        notify(db, car.host_id, f"Your {car.title} is approved and now live!", f"/host/cars/{car.id}")
        db.commit()
        flash(request, f"{car.title} approved.")
    return RedirectResponse(f"/admin/cars/{car.id}", status_code=303)


@router.post("/cars/{car_id}/reject")
async def reject_car(request: Request, car_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    car = _get(db, Car, car_id)
    note = await _field(request, "note") or "Listing did not meet verification requirements."
    car.status = CarStatus.REJECTED
    car.admin_note = note
    notify(db, car.host_id, f"Listing {car.title} was rejected: {note}", f"/host/cars/{car.id}")
    db.commit()
    flash(request, "Listing rejected.", "info")
    return RedirectResponse(f"/admin/cars/{car.id}", status_code=303)


# --------------------------------------------------------------------------- bookings & trips
@router.get("/bookings")
def bookings(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    status = request.query_params.get("status", "")
    query = db.query(Booking)
    if status in {s.value for s in BookingStatus}:
        query = query.filter(Booking.status == BookingStatus(status))
    items = query.order_by(Booking.created_at.desc()).limit(200).all()
    return templates.TemplateResponse(request, "admin/bookings.html", {"items": items, "status": status})


@router.get("/trips")
def live_trips(request: Request, admin: User = Depends(require_admin)):
    return templates.TemplateResponse(request, "admin/trips.html", {})


# --------------------------------------------------------------------------- disputes
@router.get("/disputes")
def disputes(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    status = request.query_params.get("status", "open")
    query = db.query(Dispute)
    if status in {s.value for s in DisputeStatus}:
        query = query.filter(Dispute.status == DisputeStatus(status))
    items = query.order_by(Dispute.created_at.desc()).limit(200).all()
    return templates.TemplateResponse(request, "admin/disputes.html", {"items": items, "status": status})


@router.post("/disputes/{dispute_id}/resolve")
async def resolve_dispute(request: Request, dispute_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    dispute = _get(db, Dispute, dispute_id)
    data = await request.form()
    outcome = str(data.get("outcome", ""))
    resolution = str(data.get("resolution", "")).strip()[:3000]
    if outcome not in (DisputeStatus.RESOLVED.value, DisputeStatus.DISMISSED.value) or len(resolution) < 5:
        flash(request, "Choose an outcome and write a resolution note.", "danger")
        return RedirectResponse("/admin/disputes", status_code=303)
    if dispute.status != DisputeStatus.OPEN:
        flash(request, "This dispute is already closed.", "warning")
        return RedirectResponse("/admin/disputes", status_code=303)

    dispute.status = DisputeStatus(outcome)
    dispute.resolution = resolution
    dispute.resolved_by_id = admin.id
    dispute.resolved_at = utcnow()
    booking = dispute.booking
    for party in (booking.renter_id, booking.car.host_id):
        notify(db, party, f"Dispute on booking #{booking.id} was {outcome}: {resolution[:120]}", f"/bookings/{booking.id}")
    db.commit()
    flash(request, f"Dispute #{dispute.id} {outcome}.")
    return RedirectResponse("/admin/disputes", status_code=303)


# --------------------------------------------------------------------------- chat payments
@router.get("/chat-payments")
def chat_payments(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    rows = db.query(ChatPayment).order_by(ChatPayment.paid_at.desc()).all()
    payers = {u.id: u for u in db.query(User).filter(User.id.in_({r.payer_id for r in rows})).all()} if rows else {}
    bookings = {b.id: b for b in db.query(Booking).filter(Booking.id.in_({r.booking_id for r in rows})).all()} if rows else {}
    return templates.TemplateResponse(request, "admin/chat_payments.html", {
        "rows": rows, "payers": payers, "bookings": bookings, "total": sum(r.amount for r in rows),
    })


# --------------------------------------------------------------------------- reviews
@router.get("/reviews")
def reviews(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    status = request.query_params.get("status", "all")
    query = db.query(Review)
    if status == "hidden":
        query = query.filter(Review.is_hidden.is_(True))
    elif status == "visible":
        query = query.filter(Review.is_hidden.is_(False))
    items = query.order_by(Review.created_at.desc()).limit(200).all()
    return templates.TemplateResponse(request, "admin/reviews.html", {"items": items, "status": status})


@router.post("/reviews/{review_id}/toggle-hidden")
def toggle_review(request: Request, review_id: int, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    review = _get(db, Review, review_id)
    review.is_hidden = not review.is_hidden
    db.commit()
    flash(request, f"Review #{review.id} is now {'hidden from the public' if review.is_hidden else 'visible again'}.", "info")
    return RedirectResponse("/admin/reviews", status_code=303)


# --------------------------------------------------------------------------- settings
@router.get("/settings")
def settings_page(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    return templates.TemplateResponse(request, "admin/settings.html", {"values": platform_settings.get_all(db), "errors": {}})


@router.post("/settings")
async def save_settings(request: Request, admin: User = Depends(require_admin), db: Session = Depends(get_db)):
    data = await request.form()
    values, errors = {}, {}
    limits = {
        "fuel_price_petrol": (50, 2000), "fuel_price_high_octane": (50, 2000),
        "fuel_price_diesel": (50, 2000), "service_fee_percent": (0, 50), "chat_fee": (0, 10000),
    }
    for key, (low, high) in limits.items():
        number = parse_float(str(data.get(key, "")))
        if number is None or not low <= number <= high:
            errors[key] = f"Enter a value between {low} and {high}."
        else:
            values[key] = f"{number:.2f}"
    if errors:
        return templates.TemplateResponse(
            request, "admin/settings.html",
            {"values": {**platform_settings.get_all(db), **{k: str(data.get(k, "")) for k in limits}}, "errors": errors},
            status_code=400,
        )
    platform_settings.update(db, values)
    flash(request, "Platform settings saved. New estimates and bookings use these values.")
    return RedirectResponse("/admin/settings", status_code=303)
