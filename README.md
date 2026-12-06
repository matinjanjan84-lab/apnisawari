# ApniSawari: Peer-to-Peer Car Rental for Pakistan

ApniSawari is a FastAPI and Jinja2 web app that connects **verified car owners (Hosts)** with **verified drivers (Renters)**. The **Admin** acts as the trusted middleman.

## Quick start

Requires **Python 3.10+**.

```bash
python -m venv .venv
.venv\Scripts\activate          # Windows  (macOS/Linux: source .venv/bin/activate)
pip install -r requirements.txt
python run.py                   # or: uvicorn app.main:app --reload
```

Open http://127.0.0.1:8000. On first start, the app creates the SQLite database and these demo accounts:

| Role   | E-mail                 | Password     |
|--------|------------------------|--------------|
| Admin  | admin@apnisawari.pk    | `Admin@123`  |
| Host   | host@apnisawari.pk     | `Host@1234`  |
| Renter | renter@apnisawari.pk   | `Renter@123` |

The demo host has 5 approved cars in Lahore, Islamabad and Karachi. To start with an empty database, set `SEED_DEMO=0` and delete `apnisawari.db`.

## Features by module

| Requirement | Where |
|---|---|
| **A. Auth & verification:** role-based sign-up, CNIC + licence upload, automated document checks, Police / Traffic / Excise compliance checks, admin approval | `routers/auth.py`, `routers/account.py`, `services/verification.py`, `routers/admin.py` |
| **B. Listings, search & booking:** host listing CRUD, photos, registration docs, availability blocking, search by city/model/budget/dates, map view, pickup/drop-off selection | `routers/host.py`, `routers/cars.py`, `services/availability.py`, `services/bookings.py` |
| **C. Fuel & trip estimator:** engine-size based km/l, road distance (OSRM), round-trip and local km, live fuel prices set by admin | `services/pricing.py`, `routers/api.py` (`/api/estimate`), `static/js/estimator.js` |
| **D. Dashboards:** host (fleet, requests, earnings, live tracking map), renter (reservations, cost breakdowns, navigation), admin (queues, stats, live trips, disputes, settings) | `routers/host.py`, `routers/bookings.py`, `routers/admin.py` |
| **E. Communication & handover:** WebRTC audio/video calls with no phone numbers shared, a mandatory timestamped walk-around video before the trip can start, return video, SHA-256 integrity hash | `routers/calls.py`, `static/js/call.js`, `static/js/handover.js` |
| **Ratings & reviews:** after a completed trip the renter rates the car and the host (1-5 stars + comment); averages on car cards, car pages and the host dashboard; search by minimum rating or "top rated"; admins can hide a review | `services/reviews.py`, `routers/bookings.py`, `routers/admin.py` |

## Running the tests

```bash
pip install -r requirements-dev.txt
python -m pytest tests -q
```
Tests use a throwaway database and media folder, never your real data.

## Booking lifecycle

```
pending ──host accepts──▶ confirmed ──host uploads pickup video──▶ renter accepts ──▶ active
   │                         │                                                       │
   ├─host declines─▶ rejected└─renter/host cancels─▶ cancelled      host uploads return video
   └─renter cancels─▶ cancelled                                                      ▼
                                                                                 completed
```

- Pending requests don't hold dates. When a host confirms a request, any overlapping pending requests are declined automatically.
- The renter can't start a trip until a pickup video exists, and the host can't complete it without a return video.
- Disputes can be raised on active or completed trips. Admins review them against both handover videos.

## Project layout

```
app/
  main.py            app factory: middleware, static mounts, routers
  config.py          settings from environment / .env
  database.py        SQLAlchemy engine & session
  models.py          ORM models and enums
  forms.py           server-side form parsing & validation
  dependencies.py    current user, role guards, CSRF
  security.py        PBKDF2 password hashing, CSRF tokens
  templating.py      Jinja2 setup, filters (pkr, dt…)
  services/          business logic (bookings, pricing, verification, storage…)
  routers/           HTTP routes, one module per area
  templates/         Jinja2 pages (Bootstrap 5)
  static/            CSS, JS (maps, estimator, calls, handover recorder, tracking)
media/               uploaded files (created automatically)
```

## Integrations and notes

- **Maps:** Leaflet with OpenStreetMap tiles. Road distance comes from the public OSRM demo server, with a straight-line × 1.3 fallback. Addresses come from Nominatim. No API keys are needed. For production, use your own tile, routing and geocoding providers, because the public servers have usage limits.
- **Calls:** WebRTC is peer-to-peer and only signalling goes through FastAPI WebSockets. Browsers need **HTTPS** (or `localhost`) to use the camera and microphone. The signalling registry is in memory, so run a single worker, or replace `CallRooms` with Redis pub/sub to scale. On restrictive networks you also need a TURN server.
- **Compliance checks:** Pakistani Police, Traffic and Excise departments don't offer public APIs. `services/verification.py` defines a `ComplianceProvider` interface with a simulated provider. Any CNIC or registration number ending in `0000` is flagged, so you can demo the rejection path. Admins can also record the result of a manual check.
- **Media:** car photos are public at `/media/cars/…`. CNIC and licence scans and handover videos are only served through permission-checked routes (`/files/...`). Uploads are checked for extension, size and file signature.
- **Live tracking:** the renter's phone shares GPS through the browser Geolocation API while a trip is active. Host and admin maps poll every 10 seconds.
- **Security:** PBKDF2 password hashing, signed session cookies (`SameSite=Lax`), a CSRF token on every form and JSON POST, role guards on every route, and protection against open redirects.
