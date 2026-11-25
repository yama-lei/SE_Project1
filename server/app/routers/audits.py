"""操作记录查询模块。REQ-019。

只读：不提供修改或删除接口。仅有效成员可查询；已退出成员与非成员 403。
"""
from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import AuditLog, Membership, User
from app.services import BEIJING, require_member

router = APIRouter(prefix="/books", tags=["audit"])


@router.get("/{book_id}/audits")
def list_audits(
    book_id: int,
    actor_id: int | None = None,
    action: str | None = None,
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """按操作者、操作类型、时间范围筛选操作记录（REQ-019）。

    注意：审计表的时间为 UTC 存储（与其它表 created_at 一致），这里按 UTC 比较。
    """
    require_member(db, book_id, user)
    conds = [AuditLog.book_id == book_id]
    if actor_id is not None:
        conds.append(AuditLog.actor_id == actor_id)
    if action is not None:
        conds.append(AuditLog.action == action)
    if start is not None:
        conds.append(AuditLog.created_at >= _to_utc_naive(start))
    if end is not None:
        conds.append(AuditLog.created_at <= _to_utc_naive(end))
    if start is not None and end is not None and _to_utc_naive(start) > _to_utc_naive(end):
        raise HTTPException(status_code=422, detail="起始时间不能晚于结束时间")

    total = db.execute(select(func.count()).select_from(AuditLog).where(and_(*conds))).scalar_one()
    rows = db.execute(
        select(AuditLog, User.username, Membership.active)
        .join(User, User.id == AuditLog.actor_id)
        .outerjoin(
            Membership,
            and_(Membership.user_id == AuditLog.actor_id, Membership.book_id == book_id),
        )
        .where(and_(*conds))
        .order_by(AuditLog.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    return {
        "total": total,
        "limit": limit,
        "offset": offset,
        "items": [
            {
                "id": log.id,
                "actor_id": log.actor_id,
                "actor_name": name,
                "actor_status": "在册" if active else "已退出",
                "action": log.action,
                "target_type": log.target_type,
                "target_id": log.target_id,
                "summary": log.summary,
                "created_at": log.created_at.isoformat(),
            }
            for log, name, active in rows
        ],
    }


def _to_utc_naive(value: datetime.datetime) -> datetime.datetime:
    """请求中的时间：带时区则换算为 UTC；无时区视为北京时间后换算为 UTC。"""
    if value.tzinfo is None:
        value = value.replace(tzinfo=BEIJING)
    return value.astimezone(datetime.timezone.utc).replace(tzinfo=None)
