"""Landing page and the standalone trip cost estimator."""
from fastapi import APIRouter, Depends, Request
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session, selectinload

from app.database import get_db
from app.dependencies import load_user
from app.models import Booking, BookingStatus, Car, CarStatus, User
from app.services import platform_settings
from app.templating import templates

router = APIRouter()


@router.get("/")
def home(request: Request, db: Session = Depends(get_db)):
    featured = (
        db.query(Car)
        .options(selectinload(Car.photos), selectinload(Car.reviews))
        .filter(Car.status == CarStatus.APPROVED)
        .order_by(Car.created_at.desc())
        .limit(6)
        .all()
    )
    stats = {
        "cars": db.query(Car).filter(Car.status == CarStatus.APPROVED).count(),
        "cities": db.query(Car.city).filter(Car.status == CarStatus.APPROVED).distinct().count(),
        "trips": db.query(Booking).filter(Booking.status == BookingStatus.COMPLETED).count(),
    }
    return templates.TemplateResponse(request, "public/home.html", {"featured": featured, "stats": stats})


@router.get("/dashboard")
def dashboard_redirect(user: User | None = Depends(load_user)):
    if user is None:
        return RedirectResponse("/auth/login", status_code=303)
    target = {"admin": "/admin", "host": "/host/dashboard", "renter": "/renter/dashboard"}[user.role.value]
    return RedirectResponse(target, status_code=303)


@router.get("/estimator")
def estimator(request: Request, car_id: int | None = None, db: Session = Depends(get_db)):
    cars = db.query(Car).filter(Car.status == CarStatus.APPROVED).order_by(Car.make, Car.model).all()
    config = platform_settings.get_config(db)
    return templates.TemplateResponse(
        request,
        "public/estimator.html",
        {"cars": cars, "selected_car_id": car_id, "fuel_prices": config.fuel_prices},
    )
