from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Book, Membership, Notification, User

router = APIRouter(prefix="/notifications", tags=["notify"])


@router.get("/mine")
def my_notifications(
    unread_only: bool = False,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """我的通知，新的在前。"""
    conds = [Notification.receiver_id == user.id]
    if unread_only:
        conds.append(Notification.is_read.is_(False))
    base = (
        select(Notification, Book.name)
        .join(Book, Book.id == Notification.book_id)
        .join(
            Membership,
            and_(
                Membership.user_id == user.id,
                Membership.book_id == Notification.book_id,
                Membership.active.is_(True),
            ),
        )
        .where(*conds)
    )
    total = db.execute(select(func.count()).select_from(base.subquery())).scalar_one()
    rows = db.execute(
        base.order_by(Notification.id.desc()).limit(limit).offset(offset)
    ).all()
    return {
        "total": total,
        "items": [
            {
                "id": n.id,
                "book_id": n.book_id,
                "book_name": name,
                "content": n.content,
                "is_read": n.is_read,
                "created_at": n.created_at.isoformat(),
            }
            for n, name in rows
        ],
    }


@router.post("/{notification_id}:read")
def mark_read(
    notification_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """标记已读。不可见的通知一律 404，不泄露其存在。"""
    hit = db.execute(
        select(Notification.id)
        .join(
            Membership,
            and_(
                Membership.user_id == user.id,
                Membership.book_id == Notification.book_id,
                Membership.active.is_(True),
            ),
        )
        .where(Notification.id == notification_id, Notification.receiver_id == user.id)
    ).first()
    if hit is None:
        raise HTTPException(status_code=404, detail="通知不存在")
    db.execute(update(Notification).where(Notification.id == notification_id).values(is_read=True))
    db.commit()
    return {"ok": True, "id": notification_id}
