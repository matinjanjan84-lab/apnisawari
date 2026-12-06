"""Server-side form parsing & validation.

Each form exposes ``from_form(FormData)`` and ``validate() -> dict[field, message]``
so routes can re-render the page with errors instead of returning raw 422s.
"""
import re
from dataclasses import dataclass, field
from datetime import date

from starlette.datastructures import FormData

from app.constants import CITIES
from app.models import FuelType, Role, Transmission
from app.services.verification import (
    CNIC_RE, LICENSE_RE, PHONE_RE, REGISTRATION_RE, normalize_cnic, normalize_phone,
    normalize_registration,
)

EMAIL_RE = re.compile(r"^[^@\s]+@[^@\s]+\.[^@\s]+$")


def _text(form: FormData, key: str, max_len: int = 255) -> str:
    value = form.get(key)
    return value.strip()[:max_len] if isinstance(value, str) else ""


def parse_int(raw: str) -> int | None:
    try:
        return int(raw)
    except (TypeError, ValueError):
        return None


def parse_float(raw: str) -> float | None:
    try:
        value = float(raw)
    except (TypeError, ValueError):
        return None
    return value if value == value else None  # reject NaN


def parse_date(raw: str) -> date | None:
    try:
        return date.fromisoformat(raw)
    except (TypeError, ValueError):
        return None


def _in_range(value, low, high) -> bool:
    return value is not None and low <= value <= high


# --------------------------------------------------------------------------- auth
@dataclass
class RegisterForm:
    full_name: str = ""
    email: str = ""
    phone: str = ""
    city: str = ""
    role: str = Role.RENTER.value
    password: str = ""
    confirm_password: str = ""

    @classmethod
    def from_form(cls, form: FormData) -> "RegisterForm":
        return cls(
            full_name=_text(form, "full_name", 120),
            email=_text(form, "email").lower(),
            phone=normalize_phone(_text(form, "phone", 20)),
            city=_text(form, "city", 60),
            role=_text(form, "role", 10),
            password=form.get("password") or "",
            confirm_password=form.get("confirm_password") or "",
        )

    def validate(self) -> dict[str, str]:
        errors: dict[str, str] = {}
        if len(self.full_name) < 3:
            errors["full_name"] = "Please enter your full name."
        if not EMAIL_RE.match(self.email):
            errors["email"] = "Enter a valid e-mail address."
        if not PHONE_RE.match(self.phone):
            errors["phone"] = "Enter a Pakistani mobile number, e.g. 03001234567."
        if self.city not in CITIES:
            errors["city"] = "Select your city."
        if self.role not in (Role.HOST.value, Role.RENTER.value):
            errors["role"] = "Choose whether you want to rent or list cars."
        if len(self.password) < 8 or not re.search(r"\d", self.password) or not re.search(r"[A-Za-z]", self.password):
            errors["password"] = "Use at least 8 characters with letters and numbers."
        elif self.password != self.confirm_password:
            errors["confirm_password"] = "Passwords do not match."
        return errors


@dataclass
class ProfileForm:
    full_name: str = ""
    phone: str = ""
    city: str = ""

    @classmethod
    def from_form(cls, form: FormData) -> "ProfileForm":
        return cls(
            full_name=_text(form, "full_name", 120),
            phone=normalize_phone(_text(form, "phone", 20)),
            city=_text(form, "city", 60),
        )

    def validate(self) -> dict[str, str]:
        errors = {}
        if len(self.full_name) < 3:
            errors["full_name"] = "Please enter your full name."
        if not PHONE_RE.match(self.phone):
            errors["phone"] = "Enter a Pakistani mobile number, e.g. 03001234567."
        if self.city not in CITIES:
            errors["city"] = "Select your city."
        return errors


@dataclass
class IdentityForm:
    cnic_number: str = ""
    license_number: str = ""
    license_expiry: date | None = None

    @classmethod
    def from_form(cls, form: FormData) -> "IdentityForm":
        return cls(
            cnic_number=normalize_cnic(_text(form, "cnic_number", 20)),
            license_number=_text(form, "license_number", 40).upper(),
            license_expiry=parse_date(_text(form, "license_expiry", 10)),
        )

    def validate(self) -> dict[str, str]:
        errors = {}
        if not CNIC_RE.match(self.cnic_number):
            errors["cnic_number"] = "CNIC must be 13 digits: 12345-1234567-1."
        if not LICENSE_RE.match(self.license_number):
            errors["license_number"] = "Enter your driving licence number."
        if self.license_expiry is None:
            errors["license_expiry"] = "Enter the licence expiry date."
        return errors


# --------------------------------------------------------------------------- cars
@dataclass
class CarForm:
    make: str = ""
    model: str = ""
    year: int | None = None
    engine_cc: int | None = None
    transmission: str = Transmission.MANUAL.value
    fuel_type: str = FuelType.PETROL.value
    fuel_average_kmpl: float | None = None
    seats: int | None = 5
    color: str = ""
    registration_number: str = ""
    city: str = ""
    address: str = ""
    latitude: float | None = None
    longitude: float | None = None
    daily_rate: int | None = None
    description: str = ""

    @classmethod
    def from_form(cls, form: FormData) -> "CarForm":
        return cls(
            make=_text(form, "make", 50),
            model=_text(form, "model", 50),
            year=parse_int(_text(form, "year")),
            engine_cc=parse_int(_text(form, "engine_cc")),
            transmission=_text(form, "transmission", 20),
            fuel_type=_text(form, "fuel_type", 20),
            fuel_average_kmpl=parse_float(_text(form, "fuel_average_kmpl")),
            seats=parse_int(_text(form, "seats")),
            color=_text(form, "color", 30),
            registration_number=normalize_registration(_text(form, "registration_number", 20)),
            city=_text(form, "city", 60),
            address=_text(form, "address", 255),
            latitude=parse_float(_text(form, "latitude")),
            longitude=parse_float(_text(form, "longitude")),
            daily_rate=parse_int(_text(form, "daily_rate")),
            description=_text(form, "description", 2000),
        )

    @classmethod
    def from_car(cls, car) -> "CarForm":
        return cls(**{f: getattr(car, f) for f in cls.__dataclass_fields__ if hasattr(car, f)})

    def validate(self, current_year: int) -> dict[str, str]:
        errors = {}
        if len(self.make) < 2:
            errors["make"] = "Enter the manufacturer."
        if not self.model:
            errors["model"] = "Enter the model."
        if not _in_range(self.year, 1990, current_year + 1):
            errors["year"] = f"Year must be between 1990 and {current_year + 1}."
        if not _in_range(self.engine_cc, 600, 8000):
            errors["engine_cc"] = "Engine capacity must be between 600 and 8000 cc."
        if self.transmission not in {t.value for t in Transmission}:
            errors["transmission"] = "Choose a transmission."
        if self.fuel_type not in {f.value for f in FuelType}:
            errors["fuel_type"] = "Choose a fuel type."
        if self.fuel_average_kmpl is not None and not _in_range(self.fuel_average_kmpl, 3, 40):
            errors["fuel_average_kmpl"] = "Fuel average should be between 3 and 40 km/l."
        if not _in_range(self.seats, 2, 15):
            errors["seats"] = "Seats must be between 2 and 15."
        if not REGISTRATION_RE.match(self.registration_number):
            errors["registration_number"] = "Enter a valid registration number, e.g. LEA-1234."
        if self.city not in CITIES:
            errors["city"] = "Select a city."
        if len(self.address) < 3:
            errors["address"] = "Enter the pickup address or area, e.g. E-11/4."
        if not (_in_range(self.latitude, 23.5, 37.5) and _in_range(self.longitude, 60.5, 77.5)):
            errors["latitude"] = "Pick the car's location on the map (must be inside Pakistan)."
        if not _in_range(self.daily_rate, 1000, 500000):
            errors["daily_rate"] = "Daily rate must be between Rs 1,000 and Rs 500,000."
        return errors

    def apply_to(self, car) -> None:
        for name in self.__dataclass_fields__:
            value = getattr(self, name)
            if name == "transmission":
                value = Transmission(value)
            elif name == "fuel_type":
                value = FuelType(value)
            setattr(car, name, value)


# --------------------------------------------------------------------------- bookings
@dataclass
class BookingForm:
    start_date: date | None = None
    end_date: date | None = None
    pickup_address: str = ""
    pickup_latitude: float | None = None
    pickup_longitude: float | None = None
    dropoff_address: str = ""
    dropoff_latitude: float | None = None
    dropoff_longitude: float | None = None
    destination_name: str = ""
    destination_latitude: float | None = None
    destination_longitude: float | None = None
    distance_km: float | None = None
    renter_note: str = ""
    errors: dict[str, str] = field(default_factory=dict)

    @classmethod
    def from_form(cls, form: FormData) -> "BookingForm":
        f = cls(
            start_date=parse_date(_text(form, "start_date")),
            end_date=parse_date(_text(form, "end_date")),
            pickup_address=_text(form, "pickup_address"),
            pickup_latitude=parse_float(_text(form, "pickup_latitude")),
            pickup_longitude=parse_float(_text(form, "pickup_longitude")),
            dropoff_address=_text(form, "dropoff_address"),
            dropoff_latitude=parse_float(_text(form, "dropoff_latitude")),
            dropoff_longitude=parse_float(_text(form, "dropoff_longitude")),
            destination_name=_text(form, "destination_name"),
            destination_latitude=parse_float(_text(form, "destination_latitude")),
            destination_longitude=parse_float(_text(form, "destination_longitude")),
            distance_km=parse_float(_text(form, "trip_distance_km")),
            renter_note=_text(form, "renter_note", 1000),
        )
        if f.distance_km is not None and not _in_range(f.distance_km, 0, 5000):
            f.distance_km = None
        return f

    def validate(self) -> dict[str, str]:
        if self.start_date is None or self.end_date is None:
            self.errors["dates"] = "Select pickup and return dates."
        return self.errors
