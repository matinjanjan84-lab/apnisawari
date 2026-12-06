"""Jinja2 environment: context processor, filters and globals."""
from datetime import date, datetime, timezone

from fastapi.templating import Jinja2Templates
from starlette.requests import Request

from app import models
from app.config import APP_DIR, settings
from app.constants import CITIES, PKT, local_today
from app.flash import pop_flashes
from app.security import get_csrf_token


def _context(request: Request) -> dict:
    return {
        "current_user": getattr(request.state, "user", None),
        "csrf_token": get_csrf_token(request),
        "flashes": pop_flashes(request),
        "app_name": settings.app_name,
    }


templates = Jinja2Templates(directory=str(APP_DIR / "templates"), context_processors=[_context])


# --------------------------------------------------------------------------- filters
def pkr(value) -> str:
    if value is None or value == "":
        return "—"
    return f"Rs {round(float(value)):,}"


def to_local(value: datetime | None) -> datetime | None:
    if value is None:
        return None
    return value.replace(tzinfo=timezone.utc).astimezone(PKT)


def fmt_datetime(value: datetime | None, fmt: str = "%d %b %Y, %I:%M %p") -> str:
    local = to_local(value)
    return local.strftime(fmt) if local else "—"


def fmt_date(value: date | None, fmt: str = "%d %b %Y") -> str:
    return value.strftime(fmt) if value else "—"


def label(value) -> str:
    if value is None:
        return "—"
    return value.label if hasattr(value, "label") else str(value).replace("_", " ").title()


def filesize(num: int | None) -> str:
    if not num:
        return "0 B"
    size = float(num)
    for unit in ("B", "KB", "MB", "GB"):
        if size < 1024:
            return f"{size:.0f} {unit}" if unit == "B" else f"{size:.1f} {unit}"
        size /= 1024
    return f"{size:.1f} TB"


env = templates.env
env.filters.update(pkr=pkr, dt=fmt_datetime, d=fmt_date, label=label, filesize=filesize)
env.globals.update(
    CITIES=CITIES,
    Role=models.Role,
    BookingStatus=models.BookingStatus,
    CarStatus=models.CarStatus,
    VerificationStatus=models.VerificationStatus,
    CheckStatus=models.CheckStatus,
    DisputeStatus=models.DisputeStatus,
    FuelType=models.FuelType,
    Transmission=models.Transmission,
    DocumentType=models.DocumentType,
    HandoverKind=models.HandoverKind,
    today=local_today,
)
