"""Paid text chat between a booking's renter and host.

The renter pays a one-off chat fee per booking (admin-set, ``chat_fee``) to unlock the chat; the
host chats for free. Payment here is a DUMMY: it is recorded but no real money moves and no
payment method is collected.
"""
import secrets

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import JSONResponse, RedirectResponse
from sqlalchemy.orm import Session

from app.database import get_db
from app.dependencies import require_user
from app.flash import flash
from app.models import Booking, ChatMessage, ChatPayment, User, utcnow
from app.services import bookings as booking_service
from app.services import platform_settings
from app.services.notifications import notify, notify_admins
from app.templating import templates

router = APIRouter()
MAX_LEN = 1000


def _party_booking(db: Session, booking_id: int, user: User) -> Booking:
    booking = booking_service.get_for_user(db, booking_id, user)
    if booking.renter_id != user.id and booking.car.host_id != user.id:
        raise HTTPException(403, "Only the renter and host of this booking can use the chat.")
    return booking


def _payment(db: Session, booking: Booking) -> ChatPayment | None:
    return db.query(ChatPayment).filter(ChatPayment.booking_id == booking.id).first()


def _fee(db: Session) -> int:
    return round(float(platform_settings.get_all(db)["chat_fee"]))


def _serialize(m: ChatMessage, me: User) -> dict:
    return {"id": m.id, "mine": m.sender_id == me.id, "body": m.body, "time": m.created_at.strftime("%d %b, %H:%M")}


@router.get("/bookings/{booking_id}/chat")
def chat_page(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = _party_booking(db, booking_id, user)
    payment = _payment(db, booking)
    is_renter = booking.renter_id == user.id
    messages = (
        db.query(ChatMessage).filter(ChatMessage.booking_id == booking.id).order_by(ChatMessage.id).all()
        if payment else []
    )
    return templates.TemplateResponse(request, "bookings/chat.html", {
        "booking": booking, "payment": payment, "is_renter": is_renter, "fee": _fee(db),
        "other": booking.car.host if is_renter else booking.renter,
        "messages": [_serialize(m, user) for m in messages],
        "open": booking.can_call,
    })


@router.post("/bookings/{booking_id}/chat/pay")
def pay_for_chat(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = _party_booking(db, booking_id, user)
    if booking.renter_id != user.id:
        raise HTTPException(403, "Only the renter pays for the chat; it is free for the host.")
    if not booking.can_call:
        flash(request, "Chat can only be unlocked for pending, confirmed or active bookings.", "warning")
    elif _payment(db, booking) is None:
        fee = _fee(db)
        db.add(ChatPayment(booking_id=booking.id, payer_id=user.id, amount=fee, reference="DUMMY-" + secrets.token_hex(4).upper()))
        notify(db, booking.car.host_id, f"{user.first_name} unlocked the chat for booking #{booking.id}.", f"/bookings/{booking.id}/chat")
        notify_admins(db, f"Chat fee Rs {fee:,} received for booking #{booking.id}.", "/admin/chat-payments")
        db.commit()
        flash(request, f"Dummy payment of Rs {fee:,} successful - chat unlocked.")
    return RedirectResponse(f"/bookings/{booking.id}/chat", status_code=303)


@router.post("/bookings/{booking_id}/chat/send")
async def send_message(request: Request, booking_id: int, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = _party_booking(db, booking_id, user)
    if _payment(db, booking) is None:
        return JSONResponse({"error": "Chat is locked until the renter pays the chat fee."}, status_code=402)
    if not booking.can_call:
        return JSONResponse({"error": "This booking is closed; chat is read-only."}, status_code=409)
    body = ((await request.json()).get("body") or "").strip()[:MAX_LEN]
    if not body:
        return JSONResponse({"error": "Message is empty."}, status_code=400)
    msg = ChatMessage(booking_id=booking.id, sender_id=user.id, body=body)
    db.add(msg)
    other_id = booking.car.host_id if booking.renter_id == user.id else booking.renter_id
    notify(db, other_id, f"New message from {user.first_name} (booking #{booking.id})", f"/bookings/{booking.id}/chat")
    db.commit()
    return {"message": _serialize(msg, user)}


@router.get("/bookings/{booking_id}/chat/messages")
def poll_messages(booking_id: int, after: int = 0, user: User = Depends(require_user), db: Session = Depends(get_db)):
    booking = _party_booking(db, booking_id, user)
    if _payment(db, booking) is None:
        return {"messages": []}
    rows = (db.query(ChatMessage).filter(ChatMessage.booking_id == booking.id, ChatMessage.id > after)
            .order_by(ChatMessage.id).limit(100).all())
    return {"messages": [_serialize(m, user) for m in rows]}
