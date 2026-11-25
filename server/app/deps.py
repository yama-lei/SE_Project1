from __future__ import annotations
from fastapi import Depends, Header, HTTPException
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Membership, Session as SessionModel, User


def get_current_user(
    authorization: str = Header(default=""),
    db: Session = Depends(get_db),
) -> User:
    """从 `Authorization: Bearer <token>` 解析用户。未登录一律 401。"""
    token = authorization.removeprefix("Bearer ").strip()
    if not token:
        raise HTTPException(status_code=401, detail="未登录")
    sess = db.execute(
        select(SessionModel).where(SessionModel.token == token)
    ).scalar_one_or_none()
    if sess is None:
        raise HTTPException(status_code=401, detail="未登录")
    user = db.get(User, sess.user_id)
    if user is None:
        raise HTTPException(status_code=401, detail="未登录")
    return user


def get_book_role(
    book_id: int, user: User, db: Session
) -> str | None:
    """返回用户在目标账本的有效角色；无权/已退出返回 None。"""
    m = db.execute(
        select(Membership).where(
            Membership.book_id == book_id,
            Membership.user_id == user.id,
            Membership.active.is_(True),
        )
    ).scalar_one_or_none()
    return m.role if m else None
