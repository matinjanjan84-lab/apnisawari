"""Media storage for car photos, verification documents and handover videos.

Files are written under ``settings.media_dir`` with random names. Only car
photos are publicly served; documents and videos go through permission-checked
routes (see ``app.routers.files``).
"""
import hashlib
from dataclasses import dataclass
from pathlib import Path
from uuid import uuid4

from starlette.datastructures import UploadFile

from app.config import settings

CHUNK_SIZE = 1024 * 1024

PUBLIC_CAR_DIR = "cars"
DOCUMENT_DIR = "documents"
HANDOVER_DIR = "handovers"
ALL_DIRS = (PUBLIC_CAR_DIR, DOCUMENT_DIR, HANDOVER_DIR)

IMAGE_EXTENSIONS = {".jpg", ".jpeg", ".png", ".webp"}
DOCUMENT_EXTENSIONS = IMAGE_EXTENSIONS | {".pdf"}
VIDEO_EXTENSIONS = {".mp4", ".webm", ".mov", ".m4v", ".3gp", ".mkv"}


class UploadError(ValueError):
    pass


@dataclass(frozen=True)
class StoredFile:
    rel_path: str
    original_name: str
    content_type: str
    size: int
    sha256: str


def ensure_media_dirs() -> None:
    for sub in ALL_DIRS:
        (settings.media_dir / sub).mkdir(parents=True, exist_ok=True)


def has_file(upload) -> bool:
    return isinstance(upload, UploadFile) and bool(upload.filename)


def _signature_ok(ext: str, head: bytes) -> bool:
    """Light magic-byte sniffing so a renamed file can't masquerade as an image/PDF/video."""
    if ext in {".jpg", ".jpeg"}:
        return head.startswith(b"\xff\xd8\xff")
    if ext == ".png":
        return head.startswith(b"\x89PNG\r\n\x1a\n")
    if ext == ".webp":
        return head[:4] == b"RIFF" and head[8:12] == b"WEBP"
    if ext == ".pdf":
        return head.startswith(b"%PDF")
    if ext in {".webm", ".mkv"}:
        return head.startswith(b"\x1a\x45\xdf\xa3")
    if ext in {".mp4", ".mov", ".m4v", ".3gp"}:
        return head[4:8] == b"ftyp" or head[4:8] in (b"moov", b"mdat", b"wide", b"free")
    return False


async def save_upload(upload: UploadFile, subdir: str, allowed: set[str], max_mb: int) -> StoredFile:
    original = Path(upload.filename or "").name
    ext = Path(original).suffix.lower()
    if ext not in allowed:
        raise UploadError(f"'{original}' is not an accepted file type ({', '.join(sorted(allowed))}).")

    target_dir = settings.media_dir / subdir
    target_dir.mkdir(parents=True, exist_ok=True)
    name = f"{uuid4().hex}{ext}"
    target = target_dir / name

    max_bytes = max_mb * 1024 * 1024
    hasher = hashlib.sha256()
    size = 0
    head = b""
    try:
        with target.open("wb") as out:
            while chunk := await upload.read(CHUNK_SIZE):
                if not head:
                    head = chunk[:16]
                size += len(chunk)
                if size > max_bytes:
                    raise UploadError(f"'{original}' is larger than {max_mb} MB.")
                hasher.update(chunk)
                out.write(chunk)
        if size == 0:
            raise UploadError(f"'{original}' is empty.")
        if not _signature_ok(ext, head):
            raise UploadError(f"'{original}' does not look like a valid {ext} file.")
    except BaseException:
        target.unlink(missing_ok=True)
        raise
    finally:
        await upload.close()

    return StoredFile(
        rel_path=f"{subdir}/{name}",
        original_name=original[:255],
        content_type=upload.content_type or "",
        size=size,
        sha256=hasher.hexdigest(),
    )


def absolute_path(rel_path: str) -> Path:
    """Resolve a stored relative path, refusing anything outside the media dir."""
    root = settings.media_dir.resolve()
    path = (root / rel_path).resolve()
    if root not in path.parents:
        raise UploadError("Invalid media path.")
    return path


def delete_file(rel_path: str) -> None:
    try:
        absolute_path(rel_path).unlink(missing_ok=True)
    except (UploadError, OSError):
        pass
