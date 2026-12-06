"""Ratings & reviews: who may review, validation, averages, search and moderation."""
from app.database import SessionLocal
from app.models import BookingStatus, Car, Review
from tests.conftest import csrf_token


def post_review(client, booking_id, car_rating="5", host_rating="4", comment="Great car"):
    data = {"csrf_token": csrf_token(client, f"/bookings/{booking_id}"), "comment": comment}
    if car_rating is not None:
        data["car_rating"] = car_rating
    if host_rating is not None:
        data["host_rating"] = host_rating
    return client.post(f"/bookings/{booking_id}/review", data=data, follow_redirects=False)


def review_count(booking_id: int) -> int:
    with SessionLocal() as db:
        return db.query(Review).filter(Review.booking_id == booking_id).count()


def test_renter_can_review_a_completed_trip(renter, make_booking):
    booking_id = make_booking(BookingStatus.COMPLETED)
    page = renter.get(f"/bookings/{booking_id}").text
    assert "How was your trip?" in page

    assert post_review(renter, booking_id).status_code == 303
    assert review_count(booking_id) == 1
    assert "Great car" in renter.get(f"/bookings/{booking_id}").text
    assert "How was your trip?" not in renter.get(f"/bookings/{booking_id}").text


def test_review_is_rejected_for_unfinished_trips(renter, make_booking):
    for status in (BookingStatus.PENDING, BookingStatus.CONFIRMED, BookingStatus.ACTIVE, BookingStatus.CANCELLED):
        booking_id = make_booking(status)
        post_review(renter, booking_id)
        assert review_count(booking_id) == 0, status


def test_only_one_review_per_trip(renter, make_booking):
    booking_id = make_booking(BookingStatus.COMPLETED)
    post_review(renter, booking_id, "5", "5")
    post_review(renter, booking_id, "1", "1", "changed my mind")
    with SessionLocal() as db:
        reviews = db.query(Review).filter(Review.booking_id == booking_id).all()
    assert len(reviews) == 1 and reviews[0].car_rating == 5


def test_host_and_admin_cannot_review(host, admin, make_booking):
    booking_id = make_booking(BookingStatus.COMPLETED)
    post_review(host, booking_id)
    post_review(admin, booking_id)
    assert review_count(booking_id) == 0


def test_ratings_must_be_between_1_and_5(renter, make_booking):
    for car_rating, host_rating in [("0", "5"), ("6", "5"), ("5", "abc"), (None, "5"), ("5", None)]:
        booking_id = make_booking(BookingStatus.COMPLETED)
        post_review(renter, booking_id, car_rating, host_rating)
        assert review_count(booking_id) == 0, (car_rating, host_rating)


def test_average_ratings_ignore_hidden_reviews(renter, admin, guest, make_booking):
    first, second = make_booking(BookingStatus.COMPLETED, car_id=2), make_booking(BookingStatus.COMPLETED, car_id=2)
    post_review(renter, first, "5", "5")
    post_review(renter, second, "3", "3")

    with SessionLocal() as db:
        car = db.get(Car, 2)
        assert car.rating_count == 2 and car.rating_avg == 4.0
        review_id = next(r.id for r in car.reviews if r.car_rating == 3)

    admin.post(
        f"/admin/reviews/{review_id}/toggle-hidden",
        data={"csrf_token": csrf_token(admin, "/admin/reviews")}, follow_redirects=False,
    )
    with SessionLocal() as db:
        car = db.get(Car, 2)
        assert car.rating_count == 1 and car.rating_avg == 5.0
    assert admin.get("/admin/reviews?status=hidden").status_code == 200
    assert "Great car" in guest.get("/cars/2").text  # the visible review is still public


def test_search_can_sort_and_filter_by_rating(renter, guest, make_booking):
    booking_id = make_booking(BookingStatus.COMPLETED, car_id=3)
    post_review(renter, booking_id, "5", "5", "Superb")
    top = guest.get("/cars?sort=rating")
    assert top.status_code == 200
    assert top.text.index("Civic RS") < top.text.index("Hilux Revo")  # Hilux has no reviews

    only_good = guest.get("/cars?min_rating=4").text
    assert "Civic RS" in only_good and "Hilux Revo" not in only_good


def test_pages_render_with_reviews(guest, host, admin):
    for client, path in [(guest, "/cars/1"), (guest, "/cars"), (guest, "/"), (host, "/host/dashboard"), (admin, "/admin/reviews")]:
        assert client.get(path).status_code == 200, path
