"""Profile, identity verification and notifications for the logged-in user."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.config import settings
from app.database import get_db
from app.dependencies import require_user
from app.flash import flash
from app.forms import IdentityForm, ProfileForm
from app.models import Document, DocumentType, Notification, User, VerificationStatus
from app.services import storage, verification
from app.services.notifications import notify_admins
from app.templating import templates

router = APIRouter(prefix="/account")

_IDENTITY_UPLOAD_FIELDS = {
    "cnic_front": DocumentType.CNIC_FRONT,
    "cnic_back": DocumentType.CNIC_BACK,
    "driving_license": DocumentType.DRIVING_LICENSE,
}


def _verification_page(request: Request, user: User, form: IdentityForm, errors: dict, status_code: int = 200):
    checks = verification.identity_auto_checks(user) if user.cnic_number else []
    return templates.TemplateResponse(
        request,
        "account/verification.html",
        {"form": form, "errors": errors, "checks": checks, "upload_fields": _IDENTITY_UPLOAD_FIELDS},
        status_code=status_code,
    )


@router.get("/verification")
def verification_page(request: Request, user: User = Depends(require_user)):
    if user.is_admin:
        return RedirectResponse("/admin", status_code=303)
    form = IdentityForm(user.cnic_number or "", user.license_number or "", user.license_expiry)
    return _verification_page(request, user, form, {})


@router.post("/verification")
async def submit_verification(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    if user.is_admin or user.verification_status == VerificationStatus.VERIFIED:
        return RedirectResponse("/dashboard", status_code=303)

    data = await request.form()
    form = IdentityForm.from_form(data)
    errors = form.validate()
    if not errors:
        clash = db.query(User.id).filter(User.cnic_number == form.cnic_number, User.id != user.id).first()
        if clash:
            errors["cnic_number"] = "This CNIC is already registered with another account."

    # Every required document must be either already on file or uploaded now.
    for field_name, doc_type in _IDENTITY_UPLOAD_FIELDS.items():
        if not storage.has_file(data.get(field_name)) and user.document(doc_type) is None:
            errors[field_name] = f"Upload your {doc_type.label}."
    if errors:
        return _verification_page(request, user, form, errors, 400)

    for field_name, doc_type in _IDENTITY_UPLOAD_FIELDS.items():
        upload = data.get(field_name)
        if not storage.has_file(upload):
            continue
        try:
            stored = await storage.save_upload(
                upload, storage.DOCUMENT_DIR, storage.DOCUMENT_EXTENSIONS, settings.max_document_mb
            )
        except storage.UploadError as exc:
            errors[field_name] = str(exc)
            continue
        user.documents.append(Document(
            doc_type=doc_type, file_path=stored.rel_path, original_name=stored.original_name,
            content_type=stored.content_type,
        ))

    user.cnic_number = form.cnic_number
    user.license_number = form.license_number
    user.license_expiry = form.license_expiry

    if errors:
        db.commit()  # keep the documents that did upload
        return _verification_page(request, user, form, errors, 400)

    checks = verification.identity_auto_checks(user)
    if verification.all_passed(checks):
        user.verification_status = VerificationStatus.PENDING
        user.verification_note = None
        notify_admins(db, f"{user.full_name} submitted documents for verification.", f"/admin/users/{user.id}")
        flash(request, "Documents submitted! Our team will run Police & Traffic record checks shortly.")
    else:
        flash(request, "Some automated checks failed - please review the items below.", "warning")
    db.commit()
    return RedirectResponse("/account/verification", status_code=303)


@router.get("/profile")
def profile_page(request: Request, user: User = Depends(require_user)):
    form = ProfileForm(user.full_name, user.phone, user.city)
    return templates.TemplateResponse(request, "account/profile.html", {"form": form, "errors": {}})


@router.post("/profile")
async def update_profile(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    form = ProfileForm.from_form(await request.form())
    errors = form.validate()
    if errors:
        return templates.TemplateResponse(
            request, "account/profile.html", {"form": form, "errors": errors}, status_code=400
        )
    user.full_name, user.phone, user.city = form.full_name, form.phone, form.city
    db.commit()
    flash(request, "Profile updated.")
    return RedirectResponse("/account/profile", status_code=303)


@router.get("/notifications")
def notifications_page(request: Request, user: User = Depends(require_user), db: Session = Depends(get_db)):
    items = (
        db.query(Notification)
        .filter(Notification.user_id == user.id)
        .order_by(Notification.created_at.desc())
        .limit(100)
        .all()
    )
    return templates.TemplateResponse(request, "account/notifications.html", {"items": items})


@router.post("/notifications/read-all")
def mark_all_read(user: User = Depends(require_user), db: Session = Depends(get_db)):
    db.query(Notification).filter(Notification.user_id == user.id, Notification.is_read.is_(False)).update(
        {Notification.is_read: True}
    )
    db.commit()
    return RedirectResponse("/account/notifications", status_code=303)


@router.get("/notifications/{notification_id}")
def open_notification(notification_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    item = db.get(Notification, notification_id)
    if item is None or item.user_id != user.id:
        return RedirectResponse("/account/notifications", status_code=303)
    item.is_read = True
    db.commit()
    return RedirectResponse(item.link or "/account/notifications", status_code=303)
