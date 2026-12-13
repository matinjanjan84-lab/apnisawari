"""Admin-editable platform settings (fuel prices, service fee)."""
from dataclasses import dataclass

from sqlalchemy.orm import Session

from app.models import FuelType, PlatformSetting

# Defaults in PKR - admins update these from the admin panel when OGRA revises prices.
DEFAULTS: dict[str, str] = {
    "fuel_price_petrol": "255.00",
    "fuel_price_high_octane": "290.00",
    "fuel_price_diesel": "260.00",
    "service_fee_percent": "10",
    "chat_fee": "200",
}

_FUEL_KEYS = {
    FuelType.PETROL: "fuel_price_petrol",
    FuelType.HYBRID: "fuel_price_petrol",  # hybrids run on regular petrol
    FuelType.HIGH_OCTANE: "fuel_price_high_octane",
    FuelType.DIESEL: "fuel_price_diesel",
}


@dataclass(frozen=True)
class PlatformConfig:
    fuel_prices: dict[FuelType, float]
    service_fee_percent: float

    def fuel_price(self, fuel_type: FuelType) -> float:
        return self.fuel_prices[fuel_type]


def ensure_defaults(db: Session) -> None:
    existing = {s.key for s in db.query(PlatformSetting).all()}
    for key, value in DEFAULTS.items():
        if key not in existing:
            db.add(PlatformSetting(key=key, value=value))
    db.commit()


def get_all(db: Session) -> dict[str, str]:
    values = dict(DEFAULTS)
    values.update({s.key: s.value for s in db.query(PlatformSetting).all()})
    return values


def get_config(db: Session) -> PlatformConfig:
    values = get_all(db)
    return PlatformConfig(
        fuel_prices={fuel: float(values[key]) for fuel, key in _FUEL_KEYS.items()},
        service_fee_percent=float(values["service_fee_percent"]),
    )


def update(db: Session, values: dict[str, str]) -> None:
    for key, value in values.items():
        if key not in DEFAULTS:
            continue
        setting = db.get(PlatformSetting, key)
        if setting:
            setting.value = value
        else:
            db.add(PlatformSetting(key=key, value=value))
    db.commit()
