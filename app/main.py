"""FastAPI application factory."""
from contextlib import asynccontextmanager

from fastapi import Depends, FastAPI
from fastapi.staticfiles import StaticFiles
from starlette.middleware.sessions import SessionMiddleware

from app.config import APP_DIR, settings
from app.database import SessionLocal, init_db
from app.dependencies import csrf_protect, load_user
from app.errors import register_exception_handlers
from app.routers import account, admin, api, auth, bookings, calls, cars, chat, files, host, public
from app.seed import seed_demo_data
from app.services import platform_settings
from app.services.storage import PUBLIC_CAR_DIR, ensure_media_dirs


@asynccontextmanager
async def lifespan(_app: FastAPI):
    init_db()
    with SessionLocal() as db:
        platform_settings.ensure_defaults(db)
        if settings.seed_demo:
            seed_demo_data(db)
    yield


def create_app() -> FastAPI:
    ensure_media_dirs()
    app = FastAPI(title=settings.app_name, lifespan=lifespan, docs_url="/api/docs", redoc_url=None)

    app.add_middleware(
        SessionMiddleware,
        secret_key=settings.secret_key,
        session_cookie="apnisawari_session",
        max_age=settings.session_max_age,
        same_site="lax",
        https_only=settings.https_only,
    )

    app.mount("/static", StaticFiles(directory=APP_DIR / "static"), name="static")
    # Only car photos are public. Documents & videos are served by app.routers.files.
    app.mount(f"/media/{PUBLIC_CAR_DIR}", StaticFiles(directory=settings.media_dir / PUBLIC_CAR_DIR), name="car_media")

    page_dependencies = [Depends(load_user), Depends(csrf_protect)]
    for module in (public, auth, account, cars, host, bookings, calls, chat, api, files, admin):
        app.include_router(module.router, dependencies=page_dependencies)
    app.include_router(calls.ws_router)  # websockets authenticate from the session themselves

    register_exception_handlers(app)
    return app


app = create_app()
