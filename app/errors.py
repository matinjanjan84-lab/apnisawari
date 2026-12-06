"""Application exceptions and their HTTP handlers."""
from urllib.parse import quote

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import JSONResponse, RedirectResponse
from starlette.exceptions import HTTPException as StarletteHTTPException


class LoginRequired(Exception):
    def __init__(self, next_url: str = "/"):
        self.next_url = next_url


class PermissionDenied(Exception):
    def __init__(self, message: str = "You do not have permission to access this page."):
        self.message = message


def _wants_json(request: Request) -> bool:
    return request.url.path.startswith("/api/")


def _error_page(request: Request, status_code: int, title: str, message: str):
    from app.templating import templates  # local import avoids a cycle

    return templates.TemplateResponse(
        request,
        "errors/error.html",
        {"status_code": status_code, "title": title, "message": message},
        status_code=status_code,
    )


_TITLES = {400: "Bad request", 403: "Access denied", 404: "Page not found", 405: "Not allowed"}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(LoginRequired)
    async def _login_required(request: Request, exc: LoginRequired):
        if _wants_json(request):
            return JSONResponse({"detail": "Authentication required"}, status_code=401)
        return RedirectResponse(f"/auth/login?next={quote(exc.next_url)}", status_code=303)

    @app.exception_handler(PermissionDenied)
    async def _permission_denied(request: Request, exc: PermissionDenied):
        if _wants_json(request):
            return JSONResponse({"detail": exc.message}, status_code=403)
        return _error_page(request, 403, "Access denied", exc.message)

    @app.exception_handler(StarletteHTTPException)
    async def _http_error(request: Request, exc: StarletteHTTPException):
        if _wants_json(request):
            return JSONResponse({"detail": exc.detail}, status_code=exc.status_code)
        title = _TITLES.get(exc.status_code, "Something went wrong")
        message = exc.detail if isinstance(exc.detail, str) else title
        return _error_page(request, exc.status_code, title, message)

    @app.exception_handler(RequestValidationError)
    async def _validation_error(request: Request, exc: RequestValidationError):
        if _wants_json(request):
            return JSONResponse({"detail": exc.errors()}, status_code=422)
        return _error_page(request, 400, "Bad request", "Some of the submitted values were invalid.")
