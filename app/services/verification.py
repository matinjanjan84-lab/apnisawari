"""Identity, licence and vehicle verification.

Two layers:
1. Automated document checks (format validation, expiry, required uploads) that
   run instantly when a user or host submits documents.
2. Compliance checks against Police / Traffic / Excise records. Pakistani
   authorities do not expose public APIs for these, so ``ComplianceProvider`` is
   the integration seam: the bundled ``SimulatedComplianceProvider`` returns
   deterministic results for development, and an admin can always record the
   outcome of a manual check (e.g. via the Excise e-portal or Khidmat Markaz).
"""
import hashlib
import re
from dataclasses import dataclass
from datetime import date
from typing import Protocol

from sqlalchemy.orm import Session

from app.constants import local_today
from app.models import (
    Authority, Car, CheckStatus, ComplianceCheck, DocumentType, User, utcnow,
)

CNIC_RE = re.compile(r"^\d{5}-\d{7}-\d$")
PHONE_RE = re.compile(r"^03\d{9}$")
LICENSE_RE = re.compile(r"^[A-Z0-9][A-Z0-9/\-]{4,29}$")
# e.g. LEA-1234, LE-21-5678, ICT-AB-123, BKH-123, ABC 2020-1234
REGISTRATION_RE = re.compile(r"^[A-Z]{1,4}(-[A-Z]{1,3})?-\d{1,4}(-\d{2,4})?$")

IDENTITY_DOCUMENTS = (DocumentType.CNIC_FRONT, DocumentType.CNIC_BACK, DocumentType.DRIVING_LICENSE)
VEHICLE_DOCUMENTS = (DocumentType.VEHICLE_REGISTRATION,)

PERSON_AUTHORITIES = (Authority.POLICE, Authority.TRAFFIC)
VEHICLE_AUTHORITIES = (Authority.EXCISE, Authority.POLICE)


# --------------------------------------------------------------------------- normalisers
def normalize_cnic(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    return f"{digits[:5]}-{digits[5:12]}-{digits[12:]}" if len(digits) == 13 else (raw or "").strip()


def normalize_phone(raw: str) -> str:
    digits = re.sub(r"\D", "", raw or "")
    if digits.startswith("92") and len(digits) == 12:
        digits = "0" + digits[2:]
    return digits


def normalize_registration(raw: str) -> str:
    cleaned = re.sub(r"[\s_]+", "-", (raw or "").strip().upper())
    return re.sub(r"-{2,}", "-", cleaned).strip("-")


# --------------------------------------------------------------------------- automated checks
@dataclass(frozen=True)
class CheckResult:
    name: str
    passed: bool
    detail: str


def identity_auto_checks(user: User) -> list[CheckResult]:
    results = [
        CheckResult(
            "CNIC number format",
            bool(user.cnic_number and CNIC_RE.match(user.cnic_number)),
            "13-digit CNIC in the form 12345-1234567-1",
        ),
        CheckResult(
            "Driving licence number",
            bool(user.license_number and LICENSE_RE.match(user.license_number)),
            "Licence number provided in a valid format",
        ),
    ]
    expiry = user.license_expiry
    if expiry is None:
        results.append(CheckResult("Licence validity", False, "Licence expiry date is required"))
    elif expiry < local_today():
        results.append(CheckResult("Licence validity", False, f"Licence expired on {expiry:%d %b %Y}"))
    else:
        results.append(CheckResult("Licence validity", True, f"Valid until {expiry:%d %b %Y}"))

    for doc_type in IDENTITY_DOCUMENTS:
        present = user.document(doc_type) is not None
        results.append(CheckResult(f"{doc_type.label} uploaded", present, "Clear photo or scan required"))
    return results


def vehicle_auto_checks(car: Car) -> list[CheckResult]:
    current_year = local_today().year
    return [
        CheckResult(
            "Registration number format",
            bool(REGISTRATION_RE.match(car.registration_number)),
            "e.g. LEA-1234 or ICT-AB-123",
        ),
        CheckResult(
            "Registration document uploaded",
            car.document(DocumentType.VEHICLE_REGISTRATION) is not None,
            "Registration book or smart card",
        ),
        CheckResult("At least one photo", len(car.photos) > 0, "Renters need to see the car"),
        CheckResult(
            "Model year plausible",
            1990 <= car.year <= current_year + 1,
            f"Between 1990 and {current_year + 1}",
        ),
        CheckResult("Host identity verified", car.host.is_verified, "Host must pass identity verification"),
    ]


def all_passed(results: list[CheckResult]) -> bool:
    return all(r.passed for r in results)


# --------------------------------------------------------------------------- compliance provider
@dataclass(frozen=True)
class ComplianceResult:
    status: CheckStatus
    reference: str
    note: str


class ComplianceProvider(Protocol):
    def check_person(self, authority: Authority, user: User) -> ComplianceResult: ...

    def check_vehicle(self, authority: Authority, car: Car) -> ComplianceResult: ...


class SimulatedComplianceProvider:
    """Deterministic stand-in for government record lookups.

    Records whose CNIC / registration number ends in ``0000`` (or a licence that
    has expired) are flagged so the flagged path can be demonstrated.
    """

    @staticmethod
    def _reference(authority: Authority, key: str) -> str:
        digest = hashlib.sha1(f"{authority.value}:{key}".encode()).hexdigest()[:8].upper()
        return f"{authority.value[:3].upper()}-{digest}"

    def check_person(self, authority: Authority, user: User) -> ComplianceResult:
        key = user.cnic_number or ""
        ref = self._reference(authority, key)
        if authority == Authority.TRAFFIC:
            if user.license_expiry is None or user.license_expiry < local_today():
                return ComplianceResult(CheckStatus.FLAGGED, ref, "Licence not valid on traffic police record.")
            if (user.license_number or "").endswith("0000"):
                return ComplianceResult(CheckStatus.FLAGGED, ref, "Outstanding e-challans found.")
            return ComplianceResult(CheckStatus.CLEAR, ref, "Licence valid, no pending challans.")
        if key.replace("-", "").endswith("0000"):
            return ComplianceResult(CheckStatus.FLAGGED, ref, "Record requires manual review.")
        return ComplianceResult(CheckStatus.CLEAR, ref, "No adverse record found.")

    def check_vehicle(self, authority: Authority, car: Car) -> ComplianceResult:
        ref = self._reference(authority, car.registration_number)
        flagged = car.registration_number.replace("-", "").endswith("0000")
        if authority == Authority.EXCISE:
            if flagged:
                return ComplianceResult(CheckStatus.FLAGGED, ref, "Token tax unpaid / ownership mismatch.")
            return ComplianceResult(CheckStatus.CLEAR, ref, "Registration valid, token tax paid.")
        if flagged:
            return ComplianceResult(CheckStatus.FLAGGED, ref, "Vehicle appears in stolen/snatched records.")
        return ComplianceResult(CheckStatus.CLEAR, ref, "Not reported stolen or snatched.")


compliance_provider: ComplianceProvider = SimulatedComplianceProvider()


# --------------------------------------------------------------------------- persistence helpers
def latest_checks(checks: list[ComplianceCheck], authorities: tuple[Authority, ...]) -> dict[Authority, ComplianceCheck | None]:
    latest: dict[Authority, ComplianceCheck | None] = {a: None for a in authorities}
    for check in sorted(checks, key=lambda c: c.id):
        if check.authority in latest:
            latest[check.authority] = check
    return latest


def checks_clear(checks: list[ComplianceCheck], authorities: tuple[Authority, ...]) -> bool:
    latest = latest_checks(checks, authorities)
    return all(c is not None and c.status == CheckStatus.CLEAR for c in latest.values())


def run_person_checks(db: Session, user: User, admin: User) -> None:
    for authority in PERSON_AUTHORITIES:
        result = compliance_provider.check_person(authority, user)
        db.add(ComplianceCheck(
            user_id=user.id, authority=authority, status=result.status, reference=result.reference,
            note=result.note, checked_by_id=admin.id, checked_at=utcnow(),
        ))


def run_vehicle_checks(db: Session, car: Car, admin: User) -> None:
    for authority in VEHICLE_AUTHORITIES:
        result = compliance_provider.check_vehicle(authority, car)
        db.add(ComplianceCheck(
            car_id=car.id, authority=authority, status=result.status, reference=result.reference,
            note=result.note, checked_by_id=admin.id, checked_at=utcnow(),
        ))


def license_valid_on(user: User, day: date) -> bool:
    return user.license_expiry is not None and user.license_expiry >= day
