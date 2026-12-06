"""Shared FastAPI dependencies: current user, role guards, CSRF."""
from collections.abc import Callable

from fastapi import Depends, HTTPException, Request
from sqlalchemy.orm import Session

from app.database import get_db
from app.errors import LoginRequired, PermissionDenied
from app.models import Role, User
from app.security import csrf_token_matches

_SAFE_METHODS = {"GET", "HEAD", "OPTIONS"}


def load_user(request: Request, db: Session = Depends(get_db)) -> User | None:
    """Load the logged-in user (if any) and expose it to templates via request.state."""
    user = None
    user_id = request.session.get("user_id")
    if user_id:
        user = db.get(User, user_id)
        if user is None or not user.is_active:
            request.session.clear()
            user = None
    request.state.user = user
    return user


def require_user(request: Request, user: User | None = Depends(load_user)) -> User:
    if user is None:
        next_url = request.url.path + (f"?{request.url.query}" if request.url.query else "")
        raise LoginRequired(next_url)
    return user


def require_role(*roles: Role) -> Callable[..., User]:
    def _guard(user: User = Depends(require_user)) -> User:
        if user.role not in roles:
            raise PermissionDenied()
        return user

    return _guard


require_host = require_role(Role.HOST)
require_renter = require_role(Role.RENTER)
require_admin = require_role(Role.ADMIN)


async def csrf_protect(request: Request) -> None:
    """Reject state-changing requests without a valid CSRF token (form field or header)."""
    if request.method in _SAFE_METHODS:
        return
    token = request.headers.get("x-csrf-token")
    if not token and "form" in request.headers.get("content-type", ""):
        form = await request.form()
        token = form.get("csrf_token")
    if not csrf_token_matches(request, token if isinstance(token, str) else None):
        raise HTTPException(403, "Your session expired or the form was invalid. Please refresh and try again.")
