"""Permission-checked access to private media (identity documents, handover videos)."""
from fastapi import APIRouter, Depends, HTTPException
from fastapi.responses import FileResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_user
from app.errors import PermissionDenied
from app.models import Document, HandoverLog, User
from app.services import bookings as booking_service
from app.services.storage import UploadError, absolute_path

router = APIRouter(prefix="/files")


def _send(rel_path: str, download_name: str | None = None) -> FileResponse:
    try:
        path = absolute_path(rel_path)
    except UploadError:
        raise HTTPException(404, "File not found.")
    if not path.is_file():
        raise HTTPException(404, "File not found.")
    return FileResponse(
        path,
        filename=download_name,
        content_disposition_type="inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )


@router.get("/documents/{document_id}")
def document_file(document_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    doc = db.get(Document, document_id)
    if doc is None:
        raise HTTPException(404, "File not found.")
    owner_id = doc.user_id if doc.user_id is not None else (doc.car.host_id if doc.car else None)
    if not (user.is_admin or user.id == owner_id):
        raise PermissionDenied("Verification documents are private.")
    return _send(doc.file_path, doc.original_name)


@router.get("/handovers/{log_id}")
def handover_video(log_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    log = db.get(HandoverLog, log_id)
    if log is None:
        raise HTTPException(404, "File not found.")
    booking_service.get_for_user(db, log.booking_id, user)  # raises unless party/admin
    return _send(log.video_path)
