from __future__ import annotations

import argparse
import calendar
import datetime
import sys

from sqlalchemy import select

from app.db import SessionLocal, init_db
from app.models import SavingGoal
from app.services import (
    active_member_ids,
    expense_sum_cents,
    cents_text,
    month_bounds,
    notify,
    now_beijing,
)


def remind_month_end(db, today: datetime.date) -> int:
    """月末当天，给本月设置过目标的有效成员发软件内提醒。返回发出的提醒数。"""
    if today.day != calendar.monthrange(today.year, today.month)[1]:
        return 0
    month = today.strftime("%Y-%m")
    start, end = month_bounds(month)
    goals = list(
        db.execute(
            select(SavingGoal).where(SavingGoal.month == month, SavingGoal.reminded.is_(False))
        ).scalars()
    )
    sent = 0
    for goal in goals:
        goal.reminded = True
        if goal.user_id not in active_member_ids(db, goal.book_id):
            continue
        spent = expense_sum_cents(db, goal.book_id, start, end, creator_id=goal.user_id)
        remaining = goal.allowance_cents - spent
        notify(
            db,
            goal.book_id,
            [goal.user_id],
            f"{month} 月末小结：可花剩余 {cents_text(remaining)} 元，忍住没买 {cents_text(goal.endured_cents)} 元",
        )
        sent += 1
    db.commit()
    return sent


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="app.jobs")
    sub = parser.add_subparsers(dest="job", required=True)
    month_end = sub.add_parser("month-end", help="月末储钱目标提醒")
    month_end.add_argument("--date", type=datetime.date.fromisoformat, default=None)
    args = parser.parse_args(argv)

    init_db()
    today = args.date or now_beijing().date()
    with SessionLocal() as db:
        count = remind_month_end(db, today)
    print(f"month-end {today.isoformat()}: 发出 {count} 条提醒")
    return 0


if __name__ == "__main__":
    sys.exit(main())
