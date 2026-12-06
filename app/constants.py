"""Static reference data used across the app."""
from datetime import date, datetime, timedelta, timezone

# Pakistan Standard Time (UTC+5, no DST). Timestamps are stored as naive UTC.
PKT = timezone(timedelta(hours=5), name="PKT")


def local_today() -> date:
    """Today's date in Pakistan - used for all booking date rules."""
    return datetime.now(PKT).date()

# Major cities with map centre coordinates (lat, lng).
CITIES: dict[str, tuple[float, float]] = {
    "Karachi": (24.8607, 67.0011),
    "Lahore": (31.5204, 74.3587),
    "Islamabad": (33.6844, 73.0479),
    "Rawalpindi": (33.5651, 73.0169),
    "Faisalabad": (31.4504, 73.1350),
    "Multan": (30.1575, 71.5249),
    "Peshawar": (34.0151, 71.5249),
    "Quetta": (30.1798, 66.9750),
    "Hyderabad": (25.3960, 68.3578),
    "Sialkot": (32.4945, 74.5229),
    "Gujranwala": (32.1877, 74.1945),
}
DEFAULT_CITY = "Lahore"

CAR_MAKES = [
    "Suzuki", "Toyota", "Honda", "Hyundai", "KIA", "Changan", "MG",
    "Haval", "Proton", "Daihatsu", "Nissan", "Mitsubishi", "BAIC", "Peugeot",
]

FUEL_LEVELS = ["Empty", "1/4", "1/2", "3/4", "Full"]

DISPUTE_CATEGORIES = [
    "Vehicle damage",
    "Late return",
    "Fuel level",
    "Cleanliness",
    "Payment / charges",
    "Safety concern",
    "Other",
]
