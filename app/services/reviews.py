"""Ratings & reviews: a renter rates the car and the host once a trip is completed."""
from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.models import Booking, BookingStatus, Review, User
from app.services.bookings import BookingError, party_role
from app.services.notifications import notify

MIN_RATING, MAX_RATING = 1, 5
MAX_COMMENT_LENGTH = 1000


class ReviewError(BookingError):
    """Raised with a user-facing message when a review is not allowed."""


def _valid_rating(value: int | None) -> bool:
    return value is not None and MIN_RATING <= value <= MAX_RATING


def create(
    db: Session, booking: Booking, user: User, car_rating: int | None, host_rating: int | None, comment: str,
) -> Review:
    if party_role(booking, user) != "renter":
        raise ReviewError("Only the renter of this trip can leave a review.")
    if booking.status != BookingStatus.COMPLETED:
        raise ReviewError("You can review a trip once it has been completed.")
    if booking.review is not None:
        raise ReviewError("You have already reviewed this trip.")
    if not (_valid_rating(car_rating) and _valid_rating(host_rating)):
        raise ReviewError("Please rate both the car and the host from 1 to 5 stars.")

    review = Review(
        booking_id=booking.id,
        car_id=booking.car_id,
        host_id=booking.car.host_id,
        reviewer_id=user.id,
        car_rating=car_rating,
        host_rating=host_rating,
        comment=comment.strip()[:MAX_COMMENT_LENGTH],
    )
    db.add(review)
    booking.review = review
    notify(
        db, booking.car.host_id,
        f"{user.first_name} rated your {booking.car.title}: {car_rating}★ car, {host_rating}★ host.",
        f"/bookings/{booking.id}",
    )
    return review


def rating_subquery():
    """Average car rating per car (hidden reviews excluded), for sorting & filtering search results."""
    return (
        select(Review.car_id.label("car_id"), func.avg(Review.car_rating).label("avg_rating"))
        .where(Review.is_hidden.is_(False))
        .group_by(Review.car_id)
        .subquery()
    )
