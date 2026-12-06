"""Registration, login and logout."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import load_user
from app.flash import flash
from app.forms import RegisterForm
from app.models import Role, User
from app.security import DUMMY_PASSWORD_HASH, hash_password, safe_next_url, verify_password
from app.templating import templates

router = APIRouter(prefix="/auth")


def _login(request: Request, user: User) -> None:
    request.session.clear()  # prevent session fixation; a fresh CSRF token is issued on next render
    request.session["user_id"] = user.id


@router.get("/register")
def register_page(request: Request, role: str = "renter", user: User | None = Depends(load_user)):
    if user:
        return RedirectResponse("/dashboard", status_code=303)
    form = RegisterForm(role=role if role in ("host", "renter") else "renter")
    return templates.TemplateResponse(request, "auth/register.html", {"form": form, "errors": {}})


@router.post("/register")
async def register(request: Request, db: Session = Depends(get_db)):
    form = RegisterForm.from_form(await request.form())
    errors = form.validate()
    if not errors and db.query(User.id).filter(User.email == form.email).first():
        errors["email"] = "An account with this e-mail already exists."
    if errors:
        return templates.TemplateResponse(
            request, "auth/register.html", {"form": form, "errors": errors}, status_code=400
        )

    user = User(
        full_name=form.full_name,
        email=form.email,
        phone=form.phone,
        city=form.city,
        role=Role(form.role),
        password_hash=hash_password(form.password),
    )
    db.add(user)
    db.commit()
    _login(request, user)
    flash(request, f"Welcome to ApniSawari, {user.first_name}! Verify your identity to get started.")
    return RedirectResponse("/account/verification", status_code=303)


@router.get("/login")
def login_page(request: Request, next: str = "", user: User | None = Depends(load_user)):
    if user:
        return RedirectResponse(safe_next_url(next, "/dashboard"), status_code=303)
    return templates.TemplateResponse(request, "auth/login.html", {"next": next, "email": "", "error": None})


@router.post("/login")
async def login(request: Request, db: Session = Depends(get_db)):
    form = await request.form()
    email = str(form.get("email", "")).strip().lower()
    password = str(form.get("password", ""))
    next_url = str(form.get("next", ""))

    user = db.query(User).filter(User.email == email).first()
    password_ok = verify_password(password, user.password_hash if user else DUMMY_PASSWORD_HASH)
    if not user or not password_ok:
        error = "Incorrect e-mail or password."
    elif not user.is_active:
        error = "This account has been suspended. Please contact support."
    else:
        _login(request, user)
        flash(request, f"Welcome back, {user.first_name}!")
        return RedirectResponse(safe_next_url(next_url, "/dashboard"), status_code=303)

    return templates.TemplateResponse(
        request, "auth/login.html", {"next": next_url, "email": email, "error": error}, status_code=400
    )


@router.post("/logout")
def logout(request: Request):
    request.session.clear()
    return RedirectResponse("/", status_code=303)
