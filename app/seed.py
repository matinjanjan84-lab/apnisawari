"""Demo data so the app is explorable right after the first start."""
from datetime import date

from sqlalchemy.orm import Session

from app.config import settings
from app.models import (
    Authority, Car, CarStatus, CheckStatus, ComplianceCheck, FuelType, Role, Transmission, User,
    VerificationStatus, utcnow,
)
from app.security import hash_password

DEMO_ACCOUNTS = [
    # email, password, name, role, phone, city, cnic, licence
    ("admin@apnisawari.pk", "Admin@123", "Platform Admin", Role.ADMIN, "03000000000", "Lahore", None, None),
    ("host@apnisawari.pk", "Host@1234", "Ali Raza", Role.HOST, "03001234567", "Lahore", "35202-1234567-1", "LHR-123456"),
    ("renter@apnisawari.pk", "Renter@123", "Sara Khan", Role.RENTER, "03111234567", "Lahore", "35201-7654321-2", "LHR-654321"),
]

DEMO_CARS = [
    dict(make="Toyota", model="Corolla Altis", year=2022, engine_cc=1600, transmission=Transmission.AUTOMATIC,
         fuel_type=FuelType.PETROL, fuel_average_kmpl=12.5, seats=5, color="White", registration_number="LEA-2201",
         city="Lahore", address="DHA Phase 5, Lahore", latitude=31.4697, longitude=74.4091, daily_rate=9000,
         description="Well-maintained family sedan. Cruise control, Android Auto, chilled AC."),
    dict(make="Suzuki", model="Alto VXL", year=2023, engine_cc=660, transmission=Transmission.AUTOMATIC,
         fuel_type=FuelType.PETROL, fuel_average_kmpl=20.0, seats=4, color="Silver", registration_number="LEB-3310",
         city="Lahore", address="Gulberg III, Lahore", latitude=31.5106, longitude=74.3440, daily_rate=4500,
         description="Economical city car - perfect for daily commutes."),
    dict(make="Honda", model="Civic RS", year=2023, engine_cc=1500, transmission=Transmission.AUTOMATIC,
         fuel_type=FuelType.HIGH_OCTANE, fuel_average_kmpl=None, seats=5, color="Black", registration_number="ICT-AB-778",
         city="Islamabad", address="F-7 Markaz, Islamabad", latitude=33.7215, longitude=73.0563, daily_rate=14000,
         description="Turbocharged sedan for business trips. Sunroof and premium interior."),
    dict(make="Toyota", model="Hilux Revo", year=2021, engine_cc=2800, transmission=Transmission.AUTOMATIC,
         fuel_type=FuelType.DIESEL, fuel_average_kmpl=9.5, seats=5, color="Grey", registration_number="BKH-4512",
         city="Karachi", address="Clifton Block 5, Karachi", latitude=24.8138, longitude=67.0300, daily_rate=16000,
         description="4x4 pickup ideal for northern-area tours and rough roads."),
    dict(make="Toyota", model="Aqua", year=2019, engine_cc=1500, transmission=Transmission.AUTOMATIC,
         fuel_type=FuelType.HYBRID, fuel_average_kmpl=None, seats=5, color="Blue", registration_number="LEC-1907",
         city="Lahore", address="Johar Town, Lahore", latitude=31.4697, longitude=74.2728, daily_rate=6500,
         description="Hybrid hatchback with outstanding fuel economy."),
]


def seed_demo_data(db: Session) -> None:
    if db.query(User.id).first():
        return
    now = utcnow()
    users: dict[Role, User] = {}
    for email, password, name, role, phone, city, cnic, licence in DEMO_ACCOUNTS:
        if role == Role.ADMIN:
            password = settings.admin_password
        user = User(
            email=email, password_hash=hash_password(password), full_name=name, role=role, phone=phone,
            city=city, cnic_number=cnic, license_number=licence,
            license_expiry=date(now.year + 3, 12, 31) if licence else None,
            verification_status=VerificationStatus.VERIFIED, verified_at=now,
        )
        db.add(user)
        users[role] = user
    db.flush()

    admin = users[Role.ADMIN]
    for role in (Role.HOST, Role.RENTER):
        for authority in (Authority.POLICE, Authority.TRAFFIC):
            db.add(ComplianceCheck(
                user_id=users[role].id, authority=authority, status=CheckStatus.CLEAR,
                reference="DEMO", note="Seeded demo record.", checked_by_id=admin.id, checked_at=now,
            ))

    for spec in DEMO_CARS:
        car = Car(host_id=users[Role.HOST].id, status=CarStatus.APPROVED, **spec)
        db.add(car)
        db.flush()
        for authority in (Authority.EXCISE, Authority.POLICE):
            db.add(ComplianceCheck(
                car_id=car.id, authority=authority, status=CheckStatus.CLEAR,
                reference="DEMO", note="Seeded demo record.", checked_by_id=admin.id, checked_at=now,
            ))
    db.commit()
