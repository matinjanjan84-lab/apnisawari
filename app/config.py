"""Application configuration, read from environment variables."""
import os
from pathlib import Path

APP_DIR = Path(__file__).resolve().parent
PROJECT_DIR = APP_DIR.parent


def _load_dotenv(path: Path) -> None:
    """Minimal .env loader so the project has no extra dependency for it."""
    if not path.exists():
        return
    for line in path.read_text(encoding="utf-8").splitlines():
        line = line.strip()
        if not line or line.startswith("#") or "=" not in line:
            continue
        key, value = line.split("=", 1)
        os.environ.setdefault(key.strip(), value.strip().strip('"').strip("'"))


_load_dotenv(PROJECT_DIR / ".env")


class Settings:
    app_name: str = "ApniSawari"
    secret_key: str = os.getenv("SECRET_KEY", "dev-insecure-secret-change-me")
    database_url: str = os.getenv("DATABASE_URL", f"sqlite:///{PROJECT_DIR / 'apnisawari.db'}")
    media_dir: Path = Path(os.getenv("MEDIA_DIR", str(PROJECT_DIR / "media")))
    https_only: bool = os.getenv("HTTPS_ONLY", "0") == "1"
    seed_demo: bool = os.getenv("SEED_DEMO", "1") == "1"
    # Password given to the seeded admin account. Set ADMIN_PASSWORD on any public deployment.
    admin_password: str = os.getenv("ADMIN_PASSWORD", "Admin@123")

    # Upload limits (megabytes)
    max_image_mb: int = 8
    max_document_mb: int = 10
    max_video_mb: int = 250

    # Business rules
    max_rental_days: int = 30
    session_max_age: int = 60 * 60 * 24 * 14  # 14 days


settings = Settings()
