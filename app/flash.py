"""One-time flash messages stored in the session."""
from starlette.requests import Request

_KEY = "_flashes"


def flash(request: Request, message: str, category: str = "success") -> None:
    """category: success | danger | warning | info (Bootstrap alert names)."""
    request.session.setdefault(_KEY, []).append({"message": message, "category": category})
    request.session[_KEY] = request.session[_KEY]  # mark session as modified


def pop_flashes(request: Request) -> list[dict]:
    return request.session.pop(_KEY, [])
