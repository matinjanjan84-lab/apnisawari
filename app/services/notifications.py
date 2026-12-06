"""In-app notifications (caller commits the session)."""
from sqlalchemy.orm import Session

from app.models import Notification, Role, User


def notify(db: Session, user_id: int, message: str, link: str = "", kind: str = "info") -> None:
    db.add(Notification(user_id=user_id, message=message[:255], link=link, kind=kind))


def notify_admins(db: Session, message: str, link: str = "") -> None:
    for admin_id in db.query(User.id).filter(User.role == Role.ADMIN, User.is_active.is_(True)):
        notify(db, admin_id[0], message, link)
