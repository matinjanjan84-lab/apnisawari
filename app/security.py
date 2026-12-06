"""Password hashing, CSRF tokens and redirect safety helpers (stdlib only)."""
import hashlib
import hmac
import secrets

from starlette.requests import HTTPConnection

_ALGORITHM = "pbkdf2_sha256"
_ITERATIONS = 260_000
CSRF_SESSION_KEY = "_csrf"


def hash_password(password: str) -> str:
    salt = secrets.token_hex(16)
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), _ITERATIONS)
    return f"{_ALGORITHM}${_ITERATIONS}${salt}${digest.hex()}"


def verify_password(password: str, stored_hash: str) -> bool:
    try:
        algorithm, iterations, salt, expected = stored_hash.split("$")
    except ValueError:
        return False
    if algorithm != _ALGORITHM:
        return False
    digest = hashlib.pbkdf2_hmac("sha256", password.encode(), salt.encode(), int(iterations))
    return hmac.compare_digest(digest.hex(), expected)


# Used to keep login timing uniform when the e-mail does not exist.
DUMMY_PASSWORD_HASH = hash_password(secrets.token_hex(8))


def get_csrf_token(conn: HTTPConnection) -> str:
    token = conn.session.get(CSRF_SESSION_KEY)
    if not token:
        token = secrets.token_urlsafe(32)
        conn.session[CSRF_SESSION_KEY] = token
    return token


def csrf_token_matches(conn: HTTPConnection, token: str | None) -> bool:
    expected = conn.session.get(CSRF_SESSION_KEY)
    return bool(token and expected and hmac.compare_digest(str(token), expected))


def safe_next_url(url: str | None, default: str = "/") -> str:
    """Only allow same-site relative redirects."""
    if url and url.startswith("/") and not url.startswith("//") and "\\" not in url:
        return url
    return default
