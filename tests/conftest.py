"""Test setup: every test session gets its own throwaway database and media folder."""
import os
import re
import sys
import tempfile
import warnings
from datetime import date, timedelta
from pathlib import Path

_tmp = tempfile.mkdtemp(prefix="apnisawari_test_")
os.environ["DATABASE_URL"] = f"sqlite:///{_tmp}/test.db"
os.environ["MEDIA_DIR"] = f"{_tmp}/media"
os.environ["SEED_DEMO"] = "1"
sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
warnings.filterwarnings("ignore")

import pytest  # noqa: E402
from fastapi.testclient import TestClient  # noqa: E402

from app.database import SessionLocal  # noqa: E402
from app.main import app  # noqa: E402
from app.models import Booking, BookingStatus, Car  # noqa: E402

ADMIN = ("admin@apnisawari.pk", "Admin@123")
HOST = ("host@apnisawari.pk", "Host@1234")
RENTER = ("renter@apnisawari.pk", "Renter@123")


def csrf_token(client: TestClient, path: str) -> str:
    return re.search(r'csrf-token" content="([^"]+)', client.get(path).text).group(1)


def login(client: TestClient, credentials: tuple[str, str]) -> TestClient:
    email, password = credentials
    response = client.post(
        "/auth/login",
        data={"email": email, "password": password, "csrf_token": csrf_token(client, "/auth/login")},
        follow_redirects=False,
    )
    assert response.status_code == 303, f"login failed for {email}"
    return client


@pytest.fixture(scope="session", autouse=True)
def _app_lifespan():
    with TestClient(app):  # runs startup: create tables, seed demo data
        yield


@pytest.fixture()
def guest() -> TestClient:
    return TestClient(app)


@pytest.fixture()
def renter() -> TestClient:
    return login(TestClient(app), RENTER)


@pytest.fixture()
def host() -> TestClient:
    return login(TestClient(app), HOST)


@pytest.fixture()
def admin() -> TestClient:
    return login(TestClient(app), ADMIN)


@pytest.fixture()
def make_booking():
    """Create a booking for the demo renter directly in the database."""
    counter = {"n": 0}

    def _make(status: BookingStatus, car_id: int = 1) -> int:
        counter["n"] += 1
        start = date.today() + timedelta(days=100 + counter["n"] * 5)
        with SessionLocal() as db:
            car = db.get(Car, car_id)
            booking = Booking(
                car_id=car.id, renter_id=3, start_date=start, end_date=start + timedelta(days=1), days=2,
                daily_rate=car.daily_rate, subtotal=car.daily_rate * 2, service_fee_percent=10,
                service_fee=car.daily_rate // 5, total_amount=car.daily_rate * 2 + car.daily_rate // 5,
                status=status,
            )
            db.add(booking)
            db.commit()
            return booking.id

    return _make
