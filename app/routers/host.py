"""Host area: dashboard, listing management, photos, documents, availability."""
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.constants import CAR_MAKES, CITIES, DEFAULT_CITY, local_today
from app.database import get_db
from app.dependencies import require_host
from app.errors import PermissionDenied
from app.flash import flash
from app.forms import CarForm, parse_date
from app.models import (
    Booking, BookingStatus, Car, CarBlock, CarPhoto, CarStatus, Document, DocumentType, User,
)
from app.services import storage, verification
from app.services.notifications import notify_admins
from app.templating import templates

router = APIRouter(prefix="/host")

MAX_PHOTOS = 10
_CAR_DOC_FIELDS = {
    "registration_doc": DocumentType.VEHICLE_REGISTRATION,
    "insurance_doc": DocumentType.VEHICLE_INSURANCE,
}


def _own_car(db: Session, car_id: int, host: User) -> Car:
    car = db.get(Car, car_id)
    if car is None:
        raise HTTPException(404, "Car not found.")
    if car.host_id != host.id:
        raise PermissionDenied("This listing belongs to another host.")
    return car


def _redirect_manage(car: Car) -> RedirectResponse:
    return RedirectResponse(f"/host/cars/{car.id}", status_code=303)


async def _save_photos(car: Car, uploads: list) -> list[str]:
    errors = []
    for upload in uploads:
        if not storage.has_file(upload):
            continue
        if len(car.photos) >= MAX_PHOTOS:
            errors.append(f"A listing can have at most {MAX_PHOTOS} photos.")
            break
        try:
            stored = await storage.save_upload(
                upload, storage.PUBLIC_CAR_DIR, storage.IMAGE_EXTENSIONS, settings.max_image_mb
            )
        except storage.UploadError as exc:
            errors.append(str(exc))
            continue
        car.photos.append(CarPhoto(file_path=stored.rel_path))
    return errors


async def _save_car_documents(car: Car, form) -> list[str]:
    errors = []
    for field_name, doc_type in _CAR_DOC_FIELDS.items():
        upload = form.get(field_name)
        if not storage.has_file(upload):
            continue
        try:
            stored = await storage.save_upload(
                upload, storage.DOCUMENT_DIR, storage.DOCUMENT_EXTENSIONS, settings.max_document_mb
            )
        except storage.UploadError as exc:
            errors.append(str(exc))
            continue
        car.documents.append(Document(
            doc_type=doc_type, file_path=stored.rel_path, original_name=stored.original_name,
            content_type=stored.content_type,
        ))
    return errors


def _car_form_page(request: Request, form: CarForm, errors: dict, car: Car | None = None, status_code: int = 200):
    return templates.TemplateResponse(
        request,
        "host/car_form.html",
        {
            "form": form, "errors": errors, "car": car, "makes": CAR_MAKES,
            "city_center": CITIES.get(form.city, CITIES[DEFAULT_CITY]),
        },
        status_code=status_code,
    )


def _registration_taken(db: Session, registration: str, exclude_car_id: int | None = None) -> bool:
    q = db.query(Car.id).filter(Car.registration_number == registration)
    if exclude_car_id:
        q = q.filter(Car.id != exclude_car_id)
    return q.first() is not None


# --------------------------------------------------------------------------- dashboard
@router.get("/dashboard")
def dashboard(request: Request, host: User = Depends(require_host), db: Session = Depends(get_db)):
    cars = db.query(Car).filter(Car.host_id == host.id).order_by(Car.created_at.desc()).all()
    bookings = (
        db.query(Booking).join(Car).filter(Car.host_id == host.id).order_by(Booking.start_date.desc()).all()
    )
    by_status: dict[BookingStatus, list[Booking]] = defaultdict(list)
    for b in bookings:
        by_status[b.status].append(b)

    completed = by_status[BookingStatus.COMPLETED]
    today = local_today()
    earnings_by_car: dict[int, int] = defaultdict(int)
    for b in completed:
        earnings_by_car[b.car_id] += b.subtotal

    stats = {
        "listed": sum(1 for c in cars if c.status == CarStatus.APPROVED),
        "pending_requests": len(by_status[BookingStatus.PENDING]),
        "active_trips": len(by_status[BookingStatus.ACTIVE]),
        "total_earnings": sum(b.subtotal for b in completed),
        "month_earnings": sum(
            b.subtotal for b in completed
            if b.completed_at and b.completed_at.year == today.year and b.completed_at.month == today.month
        ),
        "upcoming_earnings": sum(b.subtotal for b in by_status[BookingStatus.CONFIRMED] + by_status[BookingStatus.ACTIVE]),
    }
    return templates.TemplateResponse(
        request,
        "host/dashboard.html",
        {
            "cars": cars,
            "stats": stats,
            "pending": by_status[BookingStatus.PENDING],
            "upcoming": sorted(by_status[BookingStatus.CONFIRMED], key=lambda b: b.start_date),
            "active": by_status[BookingStatus.ACTIVE],
            "history": [b for b in bookings if b.status in (BookingStatus.COMPLETED, BookingStatus.CANCELLED, BookingStatus.REJECTED)][:15],
            "earnings_by_car": earnings_by_car,
        },
    )


# --------------------------------------------------------------------------- create / edit
@router.get("/cars/new")
def new_car_page(request: Request, host: User = Depends(require_host)):
    if not host.is_verified:
        flash(request, "Verify your identity before listing a car.", "warning")
        return RedirectResponse("/account/verification", status_code=303)
    return _car_form_page(request, CarForm(city=host.city if host.city in CITIES else DEFAULT_CITY), {})


@router.post("/cars/new")
async def create_car(request: Request, host: User = Depends(require_host), db: Session = Depends(get_db)):
    if not host.is_verified:
        raise PermissionDenied("Verify your identity before listing a car.")
    data = await request.form()
    form = CarForm.from_form(data)
    errors = form.validate(local_today().year)
    if "registration_number" not in errors and _registration_taken(db, form.registration_number):
        errors["registration_number"] = "A car with this registration number is already listed."
    if not storage.has_file(data.get("registration_doc")):
        errors["registration_doc"] = "Upload the vehicle registration document."
    if not any(storage.has_file(p) for p in data.getlist("photos")):
        errors["photos"] = "Add at least one photo."
    if errors:
        return _car_form_page(request, form, errors, status_code=400)

    car = Car(host_id=host.id, status=CarStatus.PENDING)
    form.apply_to(car)
    upload_errors = await _save_photos(car, data.getlist("photos")) + await _save_car_documents(car, data)
    db.add(car)
    db.flush()
    notify_admins(db, f"New listing awaiting approval: {car.title} ({car.registration_number}).", f"/admin/cars/{car.id}")
    db.commit()

    for message in upload_errors:
        flash(request, message, "warning")
    flash(request, "Listing created and sent for verification. It goes live once approved.")
    return _redirect_manage(car)


@router.get("/cars/{car_id}")
def manage_car(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    bookings = db.query(Booking).filter(Booking.car_id == car.id).order_by(Booking.start_date.desc()).limit(20).all()
    return templates.TemplateResponse(
        request,
        "host/car_manage.html",
        {
            "car": car,
            "checks": verification.vehicle_auto_checks(car),
            "bookings": bookings,
            "max_photos": MAX_PHOTOS,
            "doc_fields": _CAR_DOC_FIELDS,
            "upcoming_blocks": [b for b in car.blocks if b.end_date >= local_today()],
        },
    )


@router.get("/cars/{car_id}/edit")
def edit_car_page(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    return _car_form_page(request, CarForm.from_car(car), {}, car)


@router.post("/cars/{car_id}/edit")
async def update_car(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    form = CarForm.from_form(await request.form())
    errors = form.validate(local_today().year)
    if "registration_number" not in errors and _registration_taken(db, form.registration_number, car.id):
        errors["registration_number"] = "A car with this registration number is already listed."
    if errors:
        return _car_form_page(request, form, errors, car, status_code=400)

    registration_changed = form.registration_number != car.registration_number
    form.apply_to(car)
    if car.status == CarStatus.REJECTED or (registration_changed and car.status != CarStatus.PENDING):
        car.status = CarStatus.PENDING
        notify_admins(db, f"Listing updated and needs review: {car.title}.", f"/admin/cars/{car.id}")
        flash(request, "Changes saved. The listing was sent back for verification.", "info")
    else:
        flash(request, "Listing updated.")
    db.commit()
    return _redirect_manage(car)


@router.post("/cars/{car_id}/toggle")
def toggle_listing(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    if car.status == CarStatus.APPROVED:
        car.status = CarStatus.INACTIVE
        flash(request, "Listing paused. Existing bookings are unaffected.", "info")
    elif car.status == CarStatus.INACTIVE:
        car.status = CarStatus.APPROVED
        flash(request, "Listing is live again.")
    else:
        flash(request, "Only approved listings can be paused or resumed.", "warning")
    db.commit()
    return _redirect_manage(car)


# --------------------------------------------------------------------------- photos & documents
@router.post("/cars/{car_id}/photos")
async def add_photos(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    data = await request.form()
    errors = await _save_photos(car, data.getlist("photos"))
    db.commit()
    for message in errors:
        flash(request, message, "danger")
    if not errors:
        flash(request, "Photos uploaded.")
    return _redirect_manage(car)


@router.post("/cars/{car_id}/photos/{photo_id}/delete")
def delete_photo(request: Request, car_id: int, photo_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    photo = next((p for p in car.photos if p.id == photo_id), None)
    if photo is None:
        raise HTTPException(404, "Photo not found.")
    if len(car.photos) == 1:
        flash(request, "A listing needs at least one photo.", "warning")
        return _redirect_manage(car)
    path = photo.file_path
    car.photos.remove(photo)
    db.commit()
    storage.delete_file(path)
    flash(request, "Photo removed.")
    return _redirect_manage(car)


@router.post("/cars/{car_id}/documents")
async def upload_documents(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    errors = await _save_car_documents(car, await request.form())
    if car.status == CarStatus.REJECTED:
        car.status = CarStatus.PENDING
        notify_admins(db, f"Updated documents for {car.title}.", f"/admin/cars/{car.id}")
    db.commit()
    for message in errors:
        flash(request, message, "danger")
    if not errors:
        flash(request, "Documents uploaded.")
    return _redirect_manage(car)


# --------------------------------------------------------------------------- availability
@router.post("/cars/{car_id}/blocks")
async def add_block(request: Request, car_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    data = await request.form()
    start, end = parse_date(str(data.get("start_date", ""))), parse_date(str(data.get("end_date", "")))
    reason = str(data.get("reason", "")).strip()[:120]
    if not start or not end or end < start or end < local_today():
        flash(request, "Choose a valid future date range.", "danger")
        return _redirect_manage(car)
    clash = db.query(Booking.id).filter(
        Booking.car_id == car.id,
        Booking.status.in_((BookingStatus.CONFIRMED, BookingStatus.ACTIVE)),
        Booking.start_date <= end, Booking.end_date >= start,
    ).first()
    if clash:
        flash(request, f"Those dates overlap confirmed booking #{clash[0]}.", "danger")
        return _redirect_manage(car)
    car.blocks.append(CarBlock(start_date=start, end_date=end, reason=reason))
    db.commit()
    flash(request, "Dates blocked.")
    return _redirect_manage(car)


@router.post("/cars/{car_id}/blocks/{block_id}/delete")
def delete_block(request: Request, car_id: int, block_id: int, host: User = Depends(require_host), db: Session = Depends(get_db)):
    car = _own_car(db, car_id, host)
    block = next((b for b in car.blocks if b.id == block_id), None)
    if block:
        car.blocks.remove(block)
        db.commit()
        flash(request, "Dates released.")
    return _redirect_manage(car)
