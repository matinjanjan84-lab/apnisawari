"""Public car search and car detail pages."""
from urllib.parse import urlencode

from fastapi import APIRouter, Depends, HTTPException, Request
from sqlalchemy import String, cast, func, or_
from sqlalchemy.orm import Session, selectinload

from app.constants import CITIES, DEFAULT_CITY, local_today
from app.database import get_db
from app.dependencies import load_user
from app.forms import parse_date, parse_int
from app.models import Car, CarStatus, FuelType, Transmission, User
from app.services import availability, platform_settings, pricing, reviews
from app.templating import templates

router = APIRouter(prefix="/cars")

PAGE_SIZE = 12
SORT_KEYS = ("newest", "price_asc", "price_desc", "rating")


@router.get("")
def search(request: Request, db: Session = Depends(get_db)):
    q = request.query_params
    filters = {
        "city": q.get("city", ""),
        "q": q.get("q", "").strip(),
        "min_price": parse_int(q.get("min_price", "")),
        "max_price": parse_int(q.get("max_price", "")),
        "transmission": q.get("transmission", ""),
        "fuel_type": q.get("fuel_type", ""),
        "seats": parse_int(q.get("seats", "")),
        "start_date": parse_date(q.get("start_date", "")),
        "end_date": parse_date(q.get("end_date", "")),
        "min_rating": parse_int(q.get("min_rating", "")),
        "sort": q.get("sort", "newest") if q.get("sort") in SORT_KEYS else "newest",
    }
    page = max(parse_int(q.get("page", "1")) or 1, 1)

    ratings = reviews.rating_subquery()
    avg_rating = func.coalesce(ratings.c.avg_rating, 0)
    sort_order = {
        "newest": Car.created_at.desc(),
        "price_asc": Car.daily_rate.asc(),
        "price_desc": Car.daily_rate.desc(),
        "rating": avg_rating.desc(),
    }[filters["sort"]]

    query = (
        db.query(Car)
        .outerjoin(ratings, ratings.c.car_id == Car.id)
        .options(selectinload(Car.photos), selectinload(Car.reviews))
        .filter(Car.status == CarStatus.APPROVED, Car.host.has(User.is_active.is_(True)))
    )
    if filters["min_rating"]:
        query = query.filter(avg_rating >= filters["min_rating"])
    if filters["city"] in CITIES:
        query = query.filter(Car.city == filters["city"])
    # Every word must match something about the car, in any order: "suzuki mehran 2020", "2020 mehran".
    for word in filters["q"].split()[:8]:
        like = f"%{word}%"
        query = query.filter(or_(
            Car.make.ilike(like), Car.model.ilike(like), Car.color.ilike(like),
            cast(Car.year, String).ilike(like),
        ))
    if filters["min_price"]:
        query = query.filter(Car.daily_rate >= filters["min_price"])
    if filters["max_price"]:
        query = query.filter(Car.daily_rate <= filters["max_price"])
    if filters["transmission"] in {t.value for t in Transmission}:
        query = query.filter(Car.transmission == Transmission(filters["transmission"]))
    if filters["fuel_type"] in {f.value for f in FuelType}:
        query = query.filter(Car.fuel_type == FuelType(filters["fuel_type"]))
    if filters["seats"]:
        query = query.filter(Car.seats >= filters["seats"])

    start, end = filters["start_date"], filters["end_date"]
    date_error = None
    if start and end:
        if end < start or start < local_today():
            date_error = "Please choose a valid date range starting today or later."
        else:
            query = query.filter(Car.id.not_in(availability.busy_car_ids(start, end)))

    total = query.count()
    cars = query.order_by(sort_order, Car.id.desc()).offset((page - 1) * PAGE_SIZE).limit(PAGE_SIZE).all()
    center = CITIES.get(filters["city"], CITIES[DEFAULT_CITY])

    return templates.TemplateResponse(
        request,
        "cars/search.html",
        {
            "cars": cars,
            "filters": filters,
            "total": total,
            "page": page,
            "pages": max((total + PAGE_SIZE - 1) // PAGE_SIZE, 1),
            "date_error": date_error,
            "base_query": urlencode([(k, v) for k, v in q.multi_items() if k != "page"]),
            "map_center": center,
            "map_cars": [
                {"id": c.id, "title": c.title, "lat": c.latitude, "lng": c.longitude,
                 "rate": c.daily_rate, "img": c.cover_url}
                for c in cars
            ],
        },
    )


def render_detail(
    request: Request, db: Session, car: Car, user: User | None,
    values: dict | None = None, error: str | None = None, status_code: int = 200,
):
    """Shared by the GET page and the booking POST (to re-render with an error)."""
    config = platform_settings.get_config(db)
    return templates.TemplateResponse(
        request,
        "cars/detail.html",
        {
            "car": car,
            "is_owner": user is not None and user.id == car.host_id,
            "kmpl": pricing.effective_kmpl(car.engine_cc, car.fuel_type, car.fuel_average_kmpl),
            "kmpl_is_estimated": not car.fuel_average_kmpl,
            "fuel_price": config.fuel_price(car.fuel_type),
            "service_fee_percent": config.service_fee_percent,
            "busy": availability.busy_ranges(db, car, local_today()),
            "values": values or {},
            "booking_error": error,
        },
        status_code=status_code,
    )


def get_visible_car(db: Session, car_id: int, user: User | None) -> Car:
    car = db.get(Car, car_id)
    if car is None:
        raise HTTPException(404, "Car not found.")
    privileged = user is not None and (user.is_admin or user.id == car.host_id)
    if car.status != CarStatus.APPROVED and not privileged:
        raise HTTPException(404, "Car not found.")
    return car


@router.get("/{car_id}")
def detail(request: Request, car_id: int, db: Session = Depends(get_db), user: User | None = Depends(load_user)):
    car = get_visible_car(db, car_id, user)
    values = {k: request.query_params.get(k, "") for k in ("start_date", "end_date")}
    return render_detail(request, db, car, user, values)
