"""ORM 模型（对应实验二 class.puml）。

状态取值（对应 state.puml）：
草稿 draft / 已入账 posted / 已撤回 withdrawn / 已作废 voided / 已结算 settled
角色取值：owner / admin / member
"""
from __future__ import annotations

import datetime

from sqlalchemy import (
    Boolean,
    CheckConstraint,
    DateTime,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column

from app.db import Base


def _now() -> datetime.datetime:
    return datetime.datetime.now(datetime.timezone.utc)


class User(Base):
    __tablename__ = "users"
    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    username: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    password_hash: Mapped[str] = mapped_column(String(256), nullable=False)
    salt: Mapped[str] = mapped_column(String(64), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class Session(Base):
    """登录会话。Token 存库，重启不丢失，对应 REQ-022。"""

    __tablename__ = "sessions"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    token: Mapped[str] = mapped_column(String(128), unique=True, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class Book(Base):
    """账本。REQ-001：名称可重名，id 全局唯一。"""

    __tablename__ = "books"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    name: Mapped[str] = mapped_column(String(128), nullable=False)
    owner_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class Membership(Base):
    """成员关系。同一用户同一账本最多一条有效关系，REQ-002/003/024。"""

    __tablename__ = "memberships"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    role: Mapped[str] = mapped_column(String(16), nullable=False)  # owner/admin/member
    active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "book_id", name="uq_member_user_book"),
    )


class Invite(Base):
    """邀请码。默认 7 天到期，REQ-002。"""

    __tablename__ = "invites"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    code: Mapped[str] = mapped_column(String(32), unique=True, nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    expires_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class Record(Base):
    """收支记录。核心状态机载体，REQ-005/007/015/025。

    金额单位为分；version 用于乐观锁，对应 REQ-018。
    """

    __tablename__ = "records"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    creator_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    direction: Mapped[str] = mapped_column(String(8), nullable=False)  # income/expense
    occurred_at: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    txn_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    status: Mapped[str] = mapped_column(String(16), nullable=False, default="draft")
    version: Mapped[int] = mapped_column(Integer, nullable=False, default=0)

    __table_args__ = (
        CheckConstraint("amount_cents > 0", name="ck_record_amount_pos"),
        CheckConstraint("amount_cents <= 100000000", name="ck_record_amount_max"),
        Index("ix_record_book_time", "book_id", "occurred_at"),
        Index("ix_record_book_amount", "book_id", "amount_cents"),
    )


class Budget(Base):
    """月度预算。同一账本同一月份仅一条，REQ-013。"""

    __tablename__ = "budgets"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    month: Mapped[str] = mapped_column(String(7), nullable=False)  # YYYY-MM
    amount_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    alerted_80: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    alerted_100: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (UniqueConstraint("book_id", "month", name="uq_budget_book_month"),)


class Settlement(Base):
    """结算单。request_id 防重复提交，REQ-014/017。"""

    __tablename__ = "settlements"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    period_start: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    period_end: Mapped[datetime.datetime] = mapped_column(DateTime, nullable=False)
    request_id: Mapped[str] = mapped_column(String(64), unique=True, nullable=False)
    result_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_by: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class AuditLog(Base):
    """操作记录。只追加不修改，随账本永久保留，REQ-019。"""

    __tablename__ = "audit_logs"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    actor_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    action: Mapped[str] = mapped_column(String(32), nullable=False)
    target_type: Mapped[str] = mapped_column(String(32), nullable=False, default="")
    target_id: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    summary: Mapped[str] = mapped_column(Text, nullable=False, default="")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )

    __table_args__ = (Index("ix_audit_book_time", "book_id", "created_at"),)


class Notification(Base):
    """软件内部通知。只发给仍有权访问者，REQ-020。"""

    __tablename__ = "notifications"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    receiver_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    content: Mapped[str] = mapped_column(Text, nullable=False)
    is_read: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class SavingGoal(Base):
    """虚拟储钱目标。每人每账本每月一条，不进正式收支，REQ-027。"""

    __tablename__ = "saving_goals"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    month: Mapped[str] = mapped_column(String(7), nullable=False)
    allowance_cents: Mapped[int] = mapped_column(Integer, nullable=False)
    endured_cents: Mapped[int] = mapped_column(Integer, nullable=False, default=0)
    reminded: Mapped[bool] = mapped_column(Boolean, default=False, nullable=False)

    __table_args__ = (
        UniqueConstraint("user_id", "book_id", "month", name="uq_goal_user_book_month"),
    )


class IdempotencyKey(Base):
    """通用幂等键。新增/加入/结算同一 request_id 只生效一次，REQ-017。"""

    __tablename__ = "idempotency_keys"

    request_id: Mapped[str] = mapped_column(String(64), primary_key=True)
    user_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    response_json: Mapped[str] = mapped_column(Text, nullable=False, default="{}")
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class ImportBatch(Base):
    """截图导入批次。一个批次可生成多条草稿，REQ-006/016。"""

    __tablename__ = "import_batches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    book_id: Mapped[int] = mapped_column(ForeignKey("books.id"), nullable=False)
    uploader_id: Mapped[int] = mapped_column(ForeignKey("users.id"), nullable=False)
    created_at: Mapped[datetime.datetime] = mapped_column(
        DateTime, default=_now, nullable=False
    )


class ImportItem(Base):
    """识别条目。状态：ready / suspect（疑似重复）/ duplicate / failed / imported。"""

    __tablename__ = "import_items"

    id: Mapped[int] = mapped_column(Integer, primary_key=True, autoincrement=True)
    batch_id: Mapped[int] = mapped_column(ForeignKey("import_batches.id"), nullable=False)
    image_no: Mapped[int] = mapped_column(Integer, nullable=False)
    status: Mapped[str] = mapped_column(String(16), nullable=False)
    amount_cents: Mapped[int | None] = mapped_column(Integer, nullable=True)
    direction: Mapped[str | None] = mapped_column(String(8), nullable=True)
    occurred_at: Mapped[datetime.datetime | None] = mapped_column(DateTime, nullable=True)
    category: Mapped[str] = mapped_column(String(64), nullable=False, default="")
    txn_no: Mapped[str | None] = mapped_column(String(128), nullable=True)
    error: Mapped[str] = mapped_column(Text, nullable=False, default="")
    record_id: Mapped[int | None] = mapped_column(ForeignKey("records.id"), nullable=True)
