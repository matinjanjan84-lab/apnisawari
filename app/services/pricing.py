"""Rental pricing and the intelligent fuel / trip cost estimator."""
import math
from dataclasses import asdict, dataclass
from datetime import date

from app.models import FuelType

# Road distance is typically ~25-35% longer than straight-line distance in Pakistani cities.
ROAD_FACTOR = 1.3

# Typical real-world fuel economy (km/l) by engine size for petrol cars in mixed traffic.
_KMPL_BY_ENGINE_CC = [
    (800, 18.0),
    (1000, 16.0),
    (1300, 14.0),
    (1500, 12.5),
    (1800, 11.0),
    (2000, 10.0),
    (2800, 8.5),
]
_KMPL_LARGE_ENGINE = 7.0
_FUEL_TYPE_MULTIPLIER = {
    FuelType.PETROL: 1.0,
    FuelType.HIGH_OCTANE: 1.0,
    FuelType.DIESEL: 1.15,
    FuelType.HYBRID: 1.6,
}


def estimate_kmpl(engine_cc: int, fuel_type: FuelType) -> float:
    base = next((kmpl for limit, kmpl in _KMPL_BY_ENGINE_CC if engine_cc <= limit), _KMPL_LARGE_ENGINE)
    return round(base * _FUEL_TYPE_MULTIPLIER.get(fuel_type, 1.0), 1)


def effective_kmpl(engine_cc: int, fuel_type: FuelType, declared_kmpl: float | None) -> float:
    """Use the host-declared average when given, otherwise estimate from engine size."""
    return declared_kmpl if declared_kmpl and declared_kmpl > 0 else estimate_kmpl(engine_cc, fuel_type)


def rental_days(start: date, end: date) -> int:
    """Both dates are inclusive: 3rd to 5th = 3 days."""
    return (end - start).days + 1


def haversine_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    r = 6371.0
    p1, p2 = math.radians(lat1), math.radians(lat2)
    dp, dl = math.radians(lat2 - lat1), math.radians(lng2 - lng1)
    a = math.sin(dp / 2) ** 2 + math.cos(p1) * math.cos(p2) * math.sin(dl / 2) ** 2
    return 2 * r * math.asin(math.sqrt(a))


def road_distance_km(lat1: float, lng1: float, lat2: float, lng2: float) -> float:
    return round(haversine_km(lat1, lng1, lat2, lng2) * ROAD_FACTOR, 1)


@dataclass(frozen=True)
class RentalQuote:
    days: int
    daily_rate: int
    subtotal: int
    service_fee_percent: float
    service_fee: int
    total: int


@dataclass(frozen=True)
class FuelEstimate:
    distance_km: float
    kmpl: float
    fuel_type: str
    price_per_litre: float
    litres: float
    cost: int


@dataclass(frozen=True)
class TripEstimate:
    rental: RentalQuote | None
    fuel: FuelEstimate
    grand_total: int

    def as_dict(self) -> dict:
        return asdict(self)


def rental_quote(daily_rate: int, start: date, end: date, service_fee_percent: float) -> RentalQuote:
    days = rental_days(start, end)
    subtotal = daily_rate * days
    fee = round(subtotal * service_fee_percent / 100)
    return RentalQuote(days, daily_rate, subtotal, service_fee_percent, fee, subtotal + fee)


def trip_distance_km(one_way_km: float, round_trip: bool, local_km_per_day: float, days: int) -> float:
    return round(one_way_km * (2 if round_trip else 1) + local_km_per_day * days, 1)


def fuel_estimate(distance_km: float, kmpl: float, fuel_type: FuelType, price_per_litre: float) -> FuelEstimate:
    litres = distance_km / kmpl if kmpl > 0 else 0.0
    return FuelEstimate(
        distance_km=round(distance_km, 1),
        kmpl=kmpl,
        fuel_type=fuel_type.value,
        price_per_litre=price_per_litre,
        litres=round(litres, 1),
        cost=round(litres * price_per_litre),
    )


def trip_estimate(rental: RentalQuote | None, fuel: FuelEstimate) -> TripEstimate:
    return TripEstimate(rental=rental, fuel=fuel, grand_total=(rental.total if rental else 0) + fuel.cost)
