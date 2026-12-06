"""In-app audio/video calls between a booking's host and renter.

Media flows peer-to-peer over WebRTC; this module only provides the call page
and a WebSocket signalling channel (offer / answer / ICE relay) per booking.
Phone numbers are never exchanged. The room registry is in-memory, so run a
single worker (or swap ``CallRooms`` for a Redis pub/sub backend to scale out).
"""
import json
from datetime import timedelta
from urllib.parse import urlparse

from fastapi import APIRouter, Depends, Request, WebSocket, WebSocketDisconnect
from fastapi.responses import RedirectResponse
from sqlalchemy.orm import Session

from app.database import SessionLocal, get_db
from app.dependencies import require_user
from app.flash import flash
from app.models import Booking, Notification, User, utcnow
from app.services import bookings as booking_service
from app.services.notifications import notify
from app.templating import templates

router = APIRouter()
ws_router = APIRouter()

_RELAYED_TYPES = {"offer", "answer", "ice", "hangup", "media-state"}
_MAX_MESSAGE_BYTES = 64 * 1024


class CallRooms:
    def __init__(self) -> None:
        self._rooms: dict[int, dict[int, WebSocket]] = {}

    async def join(self, room_id: int, user_id: int, ws: WebSocket) -> bool:
        room = self._rooms.setdefault(room_id, {})
        if user_id in room:  # same user reconnecting from another tab
            await self._safe_close(room[user_id])
        elif len(room) >= 2:
            return False
        room[user_id] = ws
        await self.broadcast(room_id, user_id, {"type": "peer-joined"})
        await ws.send_json({"type": "joined", "peers": len(room) - 1})
        return True

    def is_present(self, room_id: int, user_id: int) -> bool:
        return user_id in self._rooms.get(room_id, {})

    async def leave(self, room_id: int, user_id: int, ws: WebSocket) -> None:
        room = self._rooms.get(room_id, {})
        if room.get(user_id) is ws:
            del room[user_id]
            await self.broadcast(room_id, user_id, {"type": "peer-left"})
        if not room:
            self._rooms.pop(room_id, None)

    async def broadcast(self, room_id: int, sender_id: int, message: dict) -> None:
        for uid, peer in list(self._rooms.get(room_id, {}).items()):
            if uid != sender_id:
                try:
                    await peer.send_json(message)
                except RuntimeError:
                    pass

    @staticmethod
    async def _safe_close(ws: WebSocket) -> None:
        try:
            await ws.close(code=4000)
        except RuntimeError:
            pass


rooms = CallRooms()


def _other_party_id(booking: Booking, user: User) -> int:
    return booking.car.host_id if booking.renter_id == user.id else booking.renter_id


@router.get("/bookings/{booking_id}/call")
def call_page(
    request: Request, booking_id: int, video: int = 1,
    user: User = Depends(require_user), db: Session = Depends(get_db),
):
    booking = booking_service.get_for_user(db, booking_id, user)
    if user.is_admin or not booking.can_call:
        flash(request, "Calls are available to the host and renter while a booking is open.", "warning")
        return RedirectResponse(f"/bookings/{booking.id}", status_code=303)

    other_id = _other_party_id(booking, user)
    link = f"/bookings/{booking.id}/call?video={1 if video else 0}"
    recent = db.query(Notification.id).filter(
        Notification.user_id == other_id, Notification.kind == "call", Notification.link == link,
        Notification.created_at >= utcnow() - timedelta(minutes=1),
    ).first()
    # Ring the other party unless they are already waiting in the call (i.e. we are answering).
    if not recent and not rooms.is_present(booking.id, other_id):
        kind = "video" if video else "voice"
        notify(db, other_id, f"Incoming {kind} call from {user.first_name} (booking #{booking.id}). Tap to join.", link, kind="call")
        db.commit()

    other = db.get(User, other_id)
    return templates.TemplateResponse(
        request, "bookings/call.html", {"booking": booking, "other": other, "video": bool(video)}
    )


def _origin_allowed(ws: WebSocket) -> bool:
    origin = ws.headers.get("origin")
    return origin is None or urlparse(origin).netloc == ws.headers.get("host")


@ws_router.websocket("/ws/bookings/{booking_id}/call")
async def call_signalling(ws: WebSocket, booking_id: int):
    user_id = ws.session.get("user_id")
    if not user_id or not _origin_allowed(ws):
        await ws.close(code=4401)
        return
    with SessionLocal() as db:
        booking = db.get(Booking, booking_id)
        allowed = (
            booking is not None and booking.can_call
            and user_id in (booking.renter_id, booking.car.host_id)
        )
    if not allowed:
        await ws.close(code=4403)
        return

    await ws.accept()
    if not await rooms.join(booking_id, user_id, ws):
        await ws.send_json({"type": "room-full"})
        await ws.close(code=4409)
        return
    try:
        while True:
            raw = await ws.receive_text()
            if len(raw) > _MAX_MESSAGE_BYTES:
                continue
            try:
                message = json.loads(raw)
            except json.JSONDecodeError:
                continue
            if isinstance(message, dict) and message.get("type") in _RELAYED_TYPES:
                await rooms.broadcast(booking_id, user_id, message)
    except WebSocketDisconnect:
        pass
    finally:
        await rooms.leave(booking_id, user_id, ws)
