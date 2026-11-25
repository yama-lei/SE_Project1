"""查询统计模块。REQ-011/012/029。

- 多条件查询：类别、成员、发生时间（北京时间，两端包含）、金额范围（两端包含）、收支方向，分页返回。
- 期间统计：只统计已入账与已结算记录；按类别、记账成员分组，分组合计与总额一致。
- 草稿仅创建者可见；已退出成员的记录保留，并在结果中标注“已退出”（REQ-003）。
"""
from __future__ import annotations

import datetime
from collections import defaultdict

from fastapi import APIRouter, Depends, HTTPException, Query
from sqlalchemy import and_, func, or_, select
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Membership, Record, User
from app.services import (
    COUNTED_STATUSES,
    VISIBLE_STATUSES,
    amount_to_cents,
    require_member,
    to_beijing,
)

router = APIRouter(prefix="/books", tags=["query"])


def _bounds(
    start: datetime.datetime | None, end: datetime.datetime | None
) -> tuple[datetime.datetime | None, datetime.datetime | None]:
    lo = to_beijing(start) if start else None
    hi = to_beijing(end) if end else None
    if lo and hi and lo > hi:
        raise HTTPException(status_code=422, detail="起始时间不能晚于结束时间")
    return lo, hi


@router.get("/{book_id}/records")
def list_records(
    book_id: int,
    category: str | None = None,
    member_id: int | None = None,
    direction: str | None = Query(default=None, pattern="^(income|expense)$"),
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
    min_amount: str | None = None,
    max_amount: str | None = None,
    limit: int = Query(default=50, ge=1, le=200),
    offset: int = Query(default=0, ge=0),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """按类别、成员、时间、金额组合查询。REQ-011。

    - 时间按北京时间的发生时间，start/end 两端包含；
    - min_amount/max_amount 为元（字符串），两端包含，允许 0；
    - 无匹配返回空列表；只返回本账本数据。
    """
    require_member(db, book_id, user)
    lo_t, hi_t = _bounds(start, end)
    lo_a = amount_to_cents(min_amount, allow_zero=True) if min_amount is not None else None
    hi_a = amount_to_cents(max_amount, allow_zero=True) if max_amount is not None else None
    if lo_a is not None and hi_a is not None and lo_a > hi_a:
        raise HTTPException(status_code=422, detail="最小金额不能大于最大金额")

    conds = [
        Record.book_id == book_id,
        or_(
            Record.status.in_(VISIBLE_STATUSES),
            and_(Record.status == "draft", Record.creator_id == user.id),
        ),
    ]
    if category is not None:
        conds.append(Record.category == category)
    if member_id is not None:
        conds.append(Record.creator_id == member_id)
    if direction is not None:
        conds.append(Record.direction == direction)
    if lo_t is not None:
        conds.append(Record.occurred_at >= lo_t)
    if hi_t is not None:
        conds.append(Record.occurred_at <= hi_t)
    if lo_a is not None:
        conds.append(Record.amount_cents >= lo_a)
    if hi_a is not None:
        conds.append(Record.amount_cents <= hi_a)

    total = db.execute(select(func.count()).select_from(Record).where(*conds)).scalar_one()
    rows = db.execute(
        select(Record, User.username, Membership.active)
        .outerjoin(User, User.id == Record.creator_id)
        .outerjoin(
            Membership,
            and_(Membership.user_id == Record.creator_id, Membership.book_id == book_id),
        )
        .where(*conds)
        .order_by(Record.occurred_at.desc(), Record.id.desc())
        .limit(limit)
        .offset(offset)
    ).all()
    items = [
        {
            "id": rec.id,
            "creator_id": rec.creator_id,
            "creator_name": name,
            "creator_status": "在册" if active else "已退出",
            "amount_cents": rec.amount_cents,
            "direction": rec.direction,
            "occurred_at": rec.occurred_at.isoformat(),
            "category": rec.category,
            "txn_no": rec.txn_no,
            "status": rec.status,
            "version": rec.version,
        }
        for rec, name, active in rows
    ]
    return {"total": total, "limit": limit, "offset": offset, "items": items}


@router.get("/{book_id}/stats")
def stats(
    book_id: int,
    start: datetime.datetime | None = None,
    end: datetime.datetime | None = None,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """期间统计。REQ-012：只计已入账与已结算；分类合计、成员合计均等于总额。"""
    require_member(db, book_id, user)
    lo_t, hi_t = _bounds(start, end)
    conds = [Record.book_id == book_id, Record.status.in_(COUNTED_STATUSES)]
    if lo_t is not None:
        conds.append(Record.occurred_at >= lo_t)
    if hi_t is not None:
        conds.append(Record.occurred_at <= hi_t)

    groups = db.execute(
        select(
            Record.category,
            Record.direction,
            Record.creator_id,
            func.sum(Record.amount_cents),
            func.count(Record.id),
        )
        .where(*conds)
        .group_by(Record.category, Record.direction, Record.creator_id)
    ).all()

    by_cat: dict[str, dict[str, int]] = defaultdict(lambda: {"income": 0, "expense": 0})
    by_mem: dict[int, dict[str, int]] = defaultdict(lambda: {"income": 0, "expense": 0})
    count = 0
    for category, direction, creator_id, amount, n in groups:
        by_cat[category][direction] += int(amount)
        by_mem[creator_id][direction] += int(amount)
        count += int(n)

    income = sum(v["income"] for v in by_cat.values())
    expense = sum(v["expense"] for v in by_cat.values())

    names = {
        m.user_id: (name, m.active)
        for m, name in db.execute(
            select(Membership, User.username)
            .join(User, User.id == Membership.user_id)
            .where(Membership.book_id == book_id)
        ).all()
    }
    member_rows = []
    for uid, amounts in sorted(by_mem.items()):
        name, active = names.get(uid, ("", False))
        member_rows.append(
            {
                "user_id": uid,
                "username": name,
                "status_label": "在册" if active else "已退出",
                "income_cents": amounts["income"],
                "expense_cents": amounts["expense"],
            }
        )

    return {
        "start": lo_t.isoformat() if lo_t else None,
        "end": hi_t.isoformat() if hi_t else None,
        "count": count,
        "income_cents": income,
        "expense_cents": expense,
        "net_cents": income - expense,
        "by_category": [
            {"category": cat, "income_cents": v["income"], "expense_cents": v["expense"]}
            for cat, v in sorted(by_cat.items())
        ],
        "by_member": member_rows,
    }
