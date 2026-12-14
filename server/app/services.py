from __future__ import annotations

import datetime
import hashlib
import json
import re
from collections.abc import Iterable

from fastapi import HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.deps import get_book_role
from app.models import (
    AuditLog,
    Book,
    Budget,
    IdempotencyKey,
    Membership,
    Notification,
    Record,
    Settlement,
    User,
)
from app.perm import can_do

BEIJING = datetime.timezone(datetime.timedelta(hours=8))
MAX_CENTS = 100_000_000  # 1000000.00 元，REQ-015
COUNTED_STATUSES = ("posted", "settled")  # 正式金额口径，REQ-012
VISIBLE_STATUSES = ("posted", "withdrawn", "voided", "settled")  # 草稿只对创建者可见
# 整数部分最多 12 位（允许前导 0），否则 int() 可能超过 4300 位上限直接抛 ValueError
_AMOUNT_RE = re.compile(r"[0-9]{1,12}(\.[0-9]{1,2})?")
_MONTH_RE = re.compile(r"[0-9]{4}-(0[1-9]|1[0-2])")


# ---------- 时间与金额口径 ----------


def now_beijing() -> datetime.datetime:
    """当前北京时间（无时区）。"""
    return datetime.datetime.now(BEIJING).replace(tzinfo=None)


def to_beijing(value: datetime.datetime) -> datetime.datetime:
    """带时区的时间转为北京时间 naive；无时区的视为已是北京时间。"""
    if value.tzinfo is None:
        return value
    try:
        return value.astimezone(BEIJING).replace(tzinfo=None)
    except OverflowError:
        # 0001-01-01 / 9999-12-31 附近的时间加上时区后会越出 datetime 范围
        raise HTTPException(status_code=422, detail="时间超出可表示范围") from None


def amount_to_cents(raw: str | None, *, allow_zero: bool = False) -> int:
    """REQ-015：人民币、最多两位小数、单笔不超过 1000000.00。非法一律 422。"""
    text = raw.strip() if isinstance(raw, str) else ""
    if not _AMOUNT_RE.fullmatch(text):
        raise HTTPException(status_code=422, detail="金额格式不正确，应为最多两位小数的数字")
    cents = int(text.split(".")[0]) * 100
    if "." in text:
        cents += int((text.split(".")[1] + "0")[:2])
    if cents == 0 and not allow_zero:
        raise HTTPException(status_code=422, detail="金额必须大于0")
    if cents > MAX_CENTS:
        raise HTTPException(status_code=422, detail="单笔金额不能超过1000000.00元")
    return cents


def cents_text(cents: int) -> str:
    """分 -> 元的展示字符串，如 5665 -> "56.65"。"""
    sign = "-" if cents < 0 else ""
    cents = abs(cents)
    return f"{sign}{cents // 100}.{cents % 100:02d}"


def month_bounds(month: str) -> tuple[datetime.datetime, datetime.datetime]:
    """YYYY-MM -> [月初, 下月初) 的北京时间区间。"""
    if not _MONTH_RE.fullmatch(month or ""):
        raise HTTPException(status_code=422, detail="月份格式应为 YYYY-MM")
    year, mon = int(month[:4]), int(month[5:])
    try:
        start = datetime.datetime(year, mon, 1)
        end = datetime.datetime(year + (mon == 12), mon % 12 + 1, 1)
    except ValueError:
        # 0000-xx 或 9999-12（下月初是 10000 年）
        raise HTTPException(status_code=422, detail="月份超出可表示范围") from None
    return start, end


def clean_rid(raw: str | None) -> str:
    """X-Request-ID 规范化；空值表示调用方不要求幂等。"""
    return (raw or "").strip()[:128]


# ---------- 权限 ----------


def require_book(db: Session, book_id: int) -> Book:
    book = db.get(Book, book_id)
    if book is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    return book


def require_member(db: Session, book_id: int, user: User) -> str:
    """有效成员返回角色；非成员或已退出一律 403（REQ-003、REQ-021）。"""
    require_book(db, book_id)
    role = get_book_role(book_id, user, db)
    if role is None:
        raise HTTPException(status_code=403, detail="无权限")
    return role


def require_action(db: Session, book_id: int, user: User, action: str) -> str:
    """校验有效成员身份及 perm.MIN_ROLE 中的动作权限。"""
    role = require_member(db, book_id, user)
    if not can_do(action, role):
        raise HTTPException(status_code=403, detail="无权限")
    return role


def active_member_ids(db: Session, book_id: int) -> list[int]:
    rows = db.execute(
        select(Membership.user_id)
        .where(Membership.book_id == book_id, Membership.active.is_(True))
        .order_by(Membership.user_id)
    ).scalars()
    return list(rows)


def take_write_lock(db: Session, book_id: int) -> None:
    """先做一次无实际变化的写，让 SQLite 在本事务内取得写锁。

    结算、转让等“先查后写”的流程必须在查询前调用，否则并发时两个事务都能通过检查。
    """
    db.execute(update(Book).where(Book.id == book_id).values(owner_id=Book.owner_id))


# ---------- 操作记录与通知 ----------


def audit(
    db: Session,
    book_id: int,
    actor_id: int,
    action: str,
    target_type: str,
    target_id: int,
    summary: str,
) -> None:
    """追加一条操作记录（只增不改，REQ-019）。与业务写入同事务。"""
    db.add(
        AuditLog(
            book_id=book_id,
            actor_id=actor_id,
            action=action,
            target_type=target_type,
            target_id=target_id,
            summary=summary,
        )
    )


def notify(db: Session, book_id: int, receiver_ids: Iterable[int], content: str) -> None:
    """发送软件内通知。只发给仍是有效成员的接收者（REQ-020）。"""
    active = set(active_member_ids(db, book_id))
    for uid in sorted({u for u in receiver_ids if u in active}):
        db.add(Notification(receiver_id=uid, book_id=book_id, content=content))


# ---------- 金额聚合 ----------


def expense_sum_cents(
    db: Session,
    book_id: int,
    start: datetime.datetime,
    end: datetime.datetime,
    creator_id: int | None = None,
) -> int:
    """区间内正式支出合计（已入账 + 已结算，REQ-012/013）。end 为开区间。"""
    stmt = select(func.coalesce(func.sum(Record.amount_cents), 0)).where(
        Record.book_id == book_id,
        Record.direction == "expense",
        Record.status.in_(COUNTED_STATUSES),
        Record.occurred_at >= start,
        Record.occurred_at < end,
    )
    if creator_id is not None:
        stmt = stmt.where(Record.creator_id == creator_id)
    return int(db.execute(stmt).scalar_one())


def check_budget_alerts(db: Session, book_id: int, month: str) -> None:
    """按使用率发送预算提醒：首次达到 80% 与首次超过 100% 各提醒一次（REQ-013）。"""
    budget = db.execute(
        select(Budget).where(Budget.book_id == book_id, Budget.month == month)
    ).scalar_one_or_none()
    if budget is None:
        return
    start, end = month_bounds(month)
    used = expense_sum_cents(db, book_id, start, end)
    members = active_member_ids(db, book_id)
    if not budget.alerted_80 and used * 100 >= budget.amount_cents * 80:
        budget.alerted_80 = True
        notify(db, book_id, members, f"{month} 预算已使用 80%（已用 {cents_text(used)} 元）")
    if not budget.alerted_100 and used > budget.amount_cents:
        budget.alerted_100 = True
        notify(
            db,
            book_id,
            members,
            f"{month} 已超出预算 {cents_text(used - budget.amount_cents)} 元，仍可继续记账",
        )


def ensure_not_settled(db: Session, book_id: int, when: datetime.datetime) -> None:
    """结算锁定：时间落在已结算期间内的账目不得再变更（REQ-014）。"""
    hit = db.execute(
        select(Settlement.id)
        .where(
            Settlement.book_id == book_id,
            Settlement.period_start <= when,
            Settlement.period_end >= when,
        )
        .limit(1)
    ).first()
    if hit is not None:
        raise HTTPException(
            status_code=409, detail="该期间已结算并锁定，请在下一期间记调整记录"
        )


# ---------- 幂等（REQ-017） ----------


def idem_key(scope: str, user_id: int, rid: str) -> str:
    """幂等键定长（64 位十六进制），避免超出 IdempotencyKey.request_id 长度。"""
    raw = f"{scope}:{user_id}:{rid}".encode()
    return hashlib.sha256(raw).hexdigest()


def read_idem(db: Session, key: str) -> dict | None:
    """已处理过则返回上次结果；未处理返回 None。"""
    if not key:
        return None
    hit = db.get(IdempotencyKey, key)
    return json.loads(hit.response_json) if hit else None


def commit_idempotent(db: Session, key: str, user_id: int, response: dict) -> dict:
    """提交业务写入与幂等记录。并发重复撞唯一约束时回滚，返回先到者的结果。"""
    if not key:
        db.commit()
        return response
    db.add(
        IdempotencyKey(
            request_id=key,
            user_id=user_id,
            response_json=json.dumps(response, ensure_ascii=False),
        )
    )
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        stored = db.get(IdempotencyKey, key)
        if stored is None:
            raise HTTPException(status_code=409, detail="请求冲突，请重试") from None
        return json.loads(stored.response_json)
    return response
