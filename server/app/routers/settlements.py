"""预算与结算模块。REQ-013/014/017/023。

预算：同一账本每月一条（upsert）；使用率首次达到 80% 与首次超过 100% 发软件内提醒。
结算：按 sequence.puml 在一个事务内完成 取锁 -> 查重复/重叠 -> 取记录 -> 分摊 -> 锁定 -> 写结算单 -> 操作记录 -> 通知。
"""
from __future__ import annotations

import datetime
import json
from collections import defaultdict

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import Budget, Record, Settlement, User
from app.services import (
    active_member_ids,
    amount_to_cents,
    audit,
    cents_text,
    check_budget_alerts,
    clean_rid,
    commit_idempotent,
    expense_sum_cents,
    idem_key,
    month_bounds,
    notify,
    read_idem,
    require_action,
    require_member,
    take_write_lock,
    to_beijing,
)

router = APIRouter(prefix="/books", tags=["settle"])


class BudgetIn(BaseModel):
    month: str = Field(pattern=r"^[0-9]{4}-(0[1-9]|1[0-2])$")
    amount: str


class SettleIn(BaseModel):
    start: datetime.datetime
    end: datetime.datetime
    participant_ids: list[int] | None = None


def _budget_view(month: str, budget: Budget | None, used: int) -> dict:
    budget_cents = budget.amount_cents if budget else None
    return {
        "month": month,
        "budget_cents": budget_cents,
        "used_cents": used,
        "remaining_cents": budget_cents - used if budget_cents is not None else None,
        "over_cents": max(used - budget_cents, 0) if budget_cents is not None else 0,
        "usage_percent": round(used * 100 / budget_cents, 2) if budget_cents else None,
    }


@router.post("/{book_id}/budgets")
def set_budget(
    book_id: int,
    body: BudgetIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """设置月度预算。仅管理员及以上；超预算不阻止记账。REQ-013。"""
    require_action(db, book_id, user, "budget")
    month_bounds(body.month)
    cents = amount_to_cents(body.amount)
    budget = db.execute(
        select(Budget).where(Budget.book_id == book_id, Budget.month == body.month)
    ).scalar_one_or_none()
    if budget is None:
        budget = Budget(book_id=book_id, month=body.month, amount_cents=cents)
        db.add(budget)
    else:
        budget.amount_cents = cents
    db.flush()  # check_budget_alerts 读库，需先让新预算可见（autoflush 已关闭）
    audit(
        db, book_id, user.id, "budget", "budget", budget.id,
        f"设置 {body.month} 月预算 {cents_text(cents)} 元",
    )
    check_budget_alerts(db, book_id, body.month)
    try:
        db.commit()
    except IntegrityError:
        # 同月份并发设置撞唯一约束：请调用方重试，保证只有一条预算
        db.rollback()
        raise HTTPException(status_code=409, detail="预算并发设置冲突，请刷新重试") from None
    used = expense_sum_cents(db, book_id, *month_bounds(body.month))
    return _budget_view(body.month, budget, used)


@router.get("/{book_id}/budgets/{month}")
def get_budget(
    book_id: int,
    month: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """查看当月预算、已用与剩余。剩余 = 预算 - 当月已入账及已结算支出。REQ-013。"""
    require_member(db, book_id, user)
    start, end = month_bounds(month)
    budget = db.execute(
        select(Budget).where(Budget.book_id == book_id, Budget.month == month)
    ).scalar_one_or_none()
    return _budget_view(month, budget, expense_sum_cents(db, book_id, start, end))


def _split(
    records: list[Record], participants: list[int], initiator_id: int
) -> dict:
    """平均分摊，除不尽的分计入发起人（若发起人不在参与者中则计入编号最小的参与者）。

    balance = 应得份额 - 实付；>0 为应补，<0 为应收。所有人 balance 之和为 0。
    """
    total = sum(r.amount_cents for r in records)
    paid: dict[int, int] = defaultdict(int)
    for r in records:
        paid[r.creator_id] += r.amount_cents
    base, remainder = divmod(total, len(participants))
    remainder_to = initiator_id if initiator_id in participants else participants[0]
    share = {uid: base for uid in participants}
    share[remainder_to] += remainder
    lines = []
    for uid in sorted(set(participants) | set(paid)):
        balance = share.get(uid, 0) - paid.get(uid, 0)
        lines.append(
            {
                "user_id": uid,
                "participant": uid in share,
                "paid_cents": paid.get(uid, 0),
                "share_cents": share.get(uid, 0),
                "pay_cents": max(balance, 0),
                "receive_cents": max(-balance, 0),
            }
        )
    return {
        "total_cents": total,
        "remainder_to": remainder_to,
        "members": lines,
    }


@router.post("/{book_id}/settlements")
def create_settlement(
    book_id: int,
    body: SettleIn,
    x_request_id: str = Header(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """发起结算。REQ-014/017/023。

    - 必须带 X-Request-ID；同一请求重复提交只生效一次，返回首次结果；
    - 期间与已有结算重叠则拒绝；
    - 纳入期间内全部已入账支出并锁定为已结算；收入记录不参与分摊、不锁定。
    """
    require_action(db, book_id, user, "settle")
    rid = clean_rid(x_request_id)
    if not rid:
        raise HTTPException(status_code=422, detail="缺少 X-Request-ID")
    key = idem_key("settle", user.id, rid)

    # 先取写锁再查重复与重叠，保证并发结算串行化
    take_write_lock(db, book_id)
    stored = read_idem(db, key)
    if stored is not None:
        return stored

    start, end = to_beijing(body.start), to_beijing(body.end)
    if start > end:
        raise HTTPException(status_code=422, detail="起始时间不能晚于结束时间")
    members = active_member_ids(db, book_id)
    participants = sorted(set(body.participant_ids)) if body.participant_ids else members
    if not participants or not set(participants) <= set(members):
        raise HTTPException(status_code=422, detail="参与成员必须是本账本有效成员")

    overlap = db.execute(
        select(Settlement.id).where(
            Settlement.book_id == book_id,
            Settlement.period_start <= end,
            Settlement.period_end >= start,
        ).limit(1)
    ).first()
    if overlap is not None:
        raise HTTPException(status_code=409, detail="期间与已有结算重叠")

    records = list(
        db.execute(
            select(Record).where(
                Record.book_id == book_id,
                Record.status == "posted",
                Record.direction == "expense",
                Record.occurred_at >= start,
                Record.occurred_at <= end,
            ).order_by(Record.id)
        ).scalars()
    )
    if not records:
        raise HTTPException(status_code=422, detail="期间内没有可结算的已入账支出")
    ids = [r.id for r in records]

    locked = db.execute(
        update(Record)
        .where(Record.id.in_(ids), Record.status == "posted")
        .values(status="settled", version=Record.version + 1)
    )
    if locked.rowcount != len(ids):
        db.rollback()
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")

    result = _split(records, participants, user.id)
    member_ids = [m["user_id"] for m in result["members"]]
    names = dict(
        db.execute(select(User.id, User.username).where(User.id.in_(member_ids))).all()
    )
    for line in result["members"]:
        line["username"] = names.get(line["user_id"], "")
    result.update(
        {
            "book_id": book_id,
            "period_start": start.isoformat(),
            "period_end": end.isoformat(),
            "record_ids": ids,
            "participant_ids": participants,
            "created_by": user.id,
        }
    )

    settlement = Settlement(
        book_id=book_id,
        period_start=start,
        period_end=end,
        request_id=key,
        result_json="{}",
        created_by=user.id,
    )
    db.add(settlement)
    db.flush()
    result["settlement_id"] = settlement.id
    settlement.result_json = json.dumps(result, ensure_ascii=False)

    audit(
        db, book_id, user.id, "settle", "settlement", settlement.id,
        f"结算 {start.isoformat()}~{end.isoformat()}，纳入 {len(ids)} 条，"
        f"总额 {cents_text(result['total_cents'])} 元",
    )
    notify(
        db, book_id, participants,
        f"账本已完成结算（{start:%Y-%m-%d}~{end:%Y-%m-%d}），"
        f"总额 {cents_text(result['total_cents'])} 元，请查看结果",
    )
    return commit_idempotent(db, key, user.id, result)


@router.get("/{book_id}/settlements")
def list_settlements(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """结算历史列表（有效成员可查看）。REQ-014 历史核对。"""
    require_member(db, book_id, user)
    rows = db.execute(
        select(Settlement).where(Settlement.book_id == book_id).order_by(Settlement.id.desc())
    ).scalars()
    return [
        {
            "id": s.id,
            "period_start": s.period_start.isoformat(),
            "period_end": s.period_end.isoformat(),
            "created_by": s.created_by,
            "created_at": s.created_at.isoformat(),
        }
        for s in rows
    ]


@router.get("/{book_id}/settlements/{settlement_id}")
def get_settlement(
    book_id: int,
    settlement_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """结算结果：每人已付、应得份额、应补/应收。结果可反复查看。"""
    require_member(db, book_id, user)
    s = db.get(Settlement, settlement_id)
    if s is None or s.book_id != book_id:
        raise HTTPException(status_code=404, detail="结算单不存在")
    return json.loads(s.result_json)
