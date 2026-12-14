"""虚拟储钱目标模块。REQ-027。

每人每账本每月一条额度；“忍住没买”只累计金额。
目标不进入正式收支、预算与结算，且全程不调用任何支付接口。
"""
from __future__ import annotations


from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel
from sqlalchemy import select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import SavingGoal, User
from app.services import (
    amount_to_cents,
    expense_sum_cents,
    month_bounds,
    now_beijing,
    require_member,
)

router = APIRouter(prefix="/books", tags=["goals"])


class GoalIn(BaseModel):
    allowance: str


class EnduredIn(BaseModel):
    amount: str


def _goal_view(db: Session, book_id: int, user_id: int, month: str) -> dict:
    start, end = month_bounds(month)
    goal = db.execute(
        select(SavingGoal).where(
            SavingGoal.user_id == user_id,
            SavingGoal.book_id == book_id,
            SavingGoal.month == month,
        )
    ).scalar_one_or_none()
    spent = expense_sum_cents(db, book_id, start, end, creator_id=user_id)
    today = now_beijing().date()
    first_day = max(today, start.date())
    days_left = max((end.date() - first_day).days, 0)
    allowance = goal.allowance_cents if goal else None
    return {
        "book_id": book_id,
        "month": month,
        "allowance_cents": allowance,
        "spent_cents": spent,
        "remaining_cents": allowance - spent if allowance is not None else None,
        "endured_cents": goal.endured_cents if goal else 0,
        "days_left": days_left,
    }


@router.get("/{book_id}/goals/{month}")
def get_goal(
    book_id: int,
    month: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """查看本人本月目标：额度、已花、剩余、忍住没买、本月剩余天数。"""
    require_member(db, book_id, user)
    month_bounds(month)
    return _goal_view(db, book_id, user.id, month)


@router.put("/{book_id}/goals/{month}")
def set_goal(
    book_id: int,
    month: str,
    body: GoalIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """设置本人本月可花额度（有则更新，每人每账本每月一条）。"""
    require_member(db, book_id, user)
    month_bounds(month)
    cents = amount_to_cents(body.allowance)
    goal = db.execute(
        select(SavingGoal).where(
            SavingGoal.user_id == user.id,
            SavingGoal.book_id == book_id,
            SavingGoal.month == month,
        )
    ).scalar_one_or_none()
    if goal is None:
        db.add(
            SavingGoal(user_id=user.id, book_id=book_id, month=month, allowance_cents=cents)
        )
    else:
        goal.allowance_cents = cents
    try:
        db.commit()
    except IntegrityError:
        # 并发的另一个请求先插入了同一条，改成更新它
        db.rollback()
        db.execute(
            update(SavingGoal)
            .where(
                SavingGoal.user_id == user.id,
                SavingGoal.book_id == book_id,
                SavingGoal.month == month,
            )
            .values(allowance_cents=cents)
        )
        db.commit()
    return _goal_view(db, book_id, user.id, month)


@router.post("/{book_id}/goals/{month}:endured")
def add_endured(
    book_id: int,
    month: str,
    body: EnduredIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """记录一笔“忍住没买”。需先设置本月额度。不进入收支统计。"""
    require_member(db, book_id, user)
    month_bounds(month)
    cents = amount_to_cents(body.amount)
    goal = db.execute(
        select(SavingGoal).where(
            SavingGoal.user_id == user.id,
            SavingGoal.book_id == book_id,
            SavingGoal.month == month,
        )
    ).scalar_one_or_none()
    if goal is None:
        raise HTTPException(status_code=409, detail="请先设置本月可花额度")
    goal.endured_cents += cents
    db.commit()
    return _goal_view(db, book_id, user.id, month)
