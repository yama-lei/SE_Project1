"""收支记录模块。REQ-005/007/015/017/025，写通状态机 + 版本号（乐观锁）。

已实现：新增草稿（幂等）、删除草稿、修改（状态不变、通知）、提交、撤回、重新提交、作废。
结算锁定（REQ-014）与预算提醒（REQ-013）在状态变化时同事务检查。
"""
from __future__ import annotations

import datetime

from fastapi import APIRouter, Depends, Header, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import delete, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_book_role, get_current_user
from app.models import AuditLog, ImportItem, Record, User
from app.perm import can_do, next_status
from app.schemas import RecordIn, RecordOut
from app.services import (
    audit,
    amount_to_cents,
    check_budget_alerts,
    clean_rid,
    commit_idempotent,
    ensure_not_settled,
    idem_key,
    notify,
    read_idem,
    to_beijing,
)

router = APIRouter(prefix="", tags=["records"])

def _get_record(db: Session, record_id: int) -> Record:
    rec = db.get(Record, record_id)
    if rec is None:
        raise HTTPException(status_code=404, detail="记录不存在")
    return rec


def _check_book_access(book_id: int, user: User, db: Session) -> str:
    role = get_book_role(book_id, user, db)
    if role is None or not can_do("read", role):
        raise HTTPException(status_code=403, detail="无权限")
    return role


def _audit(db: Session, rec: Record, actor_id: int, action: str) -> None:
    db.add(
        AuditLog(
            book_id=rec.book_id,
            actor_id=actor_id,
            action=action,
            target_type="record",
            target_id=rec.id,
            summary=f"{action} 记录#{rec.id} 金额{rec.amount_cents}分 状态{rec.status}",
        )
    )


def _record_out(rec: Record) -> RecordOut:
    return RecordOut(
        id=rec.id, status=rec.status, version=rec.version, amount_cents=rec.amount_cents
    )


@router.post("/books/{book_id}/records", response_model=RecordOut)
def create_record(
    book_id: int,
    body: RecordIn,
    x_request_id: str = Header(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """手动新增，生成草稿。REQ-005/015/017。

    带 X-Request-ID 时同一请求重试只产生一条记录，重试返回首次结果。
    """
    _check_book_access(book_id, user, db)
    cents = amount_to_cents(body.amount)
    rid = clean_rid(x_request_id)
    key = idem_key("create_record", user.id, rid) if rid else ""
    stored = read_idem(db, key)
    if stored is not None:
        return RecordOut(**stored)
    rec = Record(
        book_id=book_id,
        creator_id=user.id,
        amount_cents=cents,
        direction=body.direction,
        occurred_at=to_beijing(body.occurred_at),
        category=body.category,
        txn_no=body.txn_no,
        status="draft",
        version=0,
    )
    db.add(rec)
    db.flush()
    _audit(db, rec, user.id, "create")
    return RecordOut(
        **commit_idempotent(db, key, user.id, _record_out(rec).model_dump())
    )


class RecordPatch(BaseModel):
    """修改入参。金额用字符串传入（如 "12.34"）并按 REQ-015 校验；未传字段保持不变。"""

    amount: str | None = None
    direction: str | None = Field(default=None, pattern="^(income|expense)$")
    occurred_at: datetime.datetime | None = None
    category: str | None = Field(default=None, max_length=64)
    txn_no: str | None = Field(default=None, max_length=128)


@router.patch("/records/{record_id}", response_model=RecordOut)
def edit_record(
    record_id: int,
    version: int,
    body: RecordPatch,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """修改记录。REQ-007/025。

    - 草稿、已撤回：仅创建者，状态不变；
    - 已入账：创建者或管理员，状态不变；管理员改他人记录时通知创建者；
    - 已作废、已结算：拒绝。
    更新为条件 UPDATE（WHERE version = 旧版本），版本不符即 409（REQ-018）。
    """
    rec = _get_record(db, record_id)
    role = _check_book_access(rec.book_id, user, db)
    if rec.version != version:
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    if rec.status in ("voided", "settled"):
        raise HTTPException(status_code=409, detail="当前状态不允许修改")
    is_creator = rec.creator_id == user.id
    if rec.status == "posted":
        if not is_creator and not can_do("edit_any", role):
            raise HTTPException(status_code=403, detail="只能修改本人记录")
        ensure_not_settled(db, rec.book_id, rec.occurred_at)
    elif not is_creator:
        raise HTTPException(status_code=403, detail="只能修改本人记录")

    values: dict = {}
    if body.amount is not None:
        values["amount_cents"] = amount_to_cents(body.amount)
    if body.direction is not None:
        values["direction"] = body.direction
    if body.occurred_at is not None:
        new_at = to_beijing(body.occurred_at)
        if rec.status == "posted":
            ensure_not_settled(db, rec.book_id, new_at)
        values["occurred_at"] = new_at
    if body.category is not None:
        values["category"] = body.category.strip()
    if body.txn_no is not None:
        values["txn_no"] = body.txn_no.strip() or None
    if not values:
        return _record_out(rec)

    res = db.execute(
        update(Record)
        .where(Record.id == rec.id, Record.version == version)
        .values(**values, version=Record.version + 1)
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    db.refresh(rec)
    audit(
        db,
        rec.book_id,
        user.id,
        "edit",
        "record",
        rec.id,
        f"修改记录#{rec.id}：{', '.join(sorted(values))}",
    )
    if rec.status == "posted":
        if not is_creator:
            notify(db, rec.book_id, [rec.creator_id], f"{user.username} 修改了你的记录#{rec.id}")
        check_budget_alerts(db, rec.book_id, rec.occurred_at.strftime("%Y-%m"))
    db.commit()
    return _record_out(rec)


@router.delete("/records/{record_id}")
def delete_draft(
    record_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """删除草稿。REQ-025：仅创建者删除草稿；已入账记录须走作废。"""
    rec = _get_record(db, record_id)
    _check_book_access(rec.book_id, user, db)
    if rec.creator_id != user.id:
        raise HTTPException(status_code=403, detail="只能删除本人草稿")
    if rec.status != "draft":
        raise HTTPException(status_code=409, detail="仅草稿可删除，已入账记录请作废")
    if rec.version != version:
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    summary = f"删除草稿#{rec.id} 金额{rec.amount_cents}分"
    book_id = rec.book_id
    res = db.execute(
        delete(Record).where(
            Record.id == rec.id, Record.version == version, Record.status == "draft"
        )
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    # 截图导入条目若指向该草稿，解除关联并退回待确认，避免悬空引用
    db.execute(
        update(ImportItem)
        .where(ImportItem.record_id == record_id)
        .values(record_id=None, status="ready")
    )
    audit(db, book_id, user.id, "delete", "record", record_id, summary)
    db.commit()
    return {"ok": True, "id": record_id}


def _transition(
    db: Session, user: User, record_id: int, action: str, version: int
) -> RecordOut:
    """通用状态转换：校验版本（乐观锁）+ 角色 + 白名单。REQ-018/025。"""
    rec = _get_record(db, record_id)
    role = _check_book_access(rec.book_id, user, db)
    if rec.version != version:
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    nxt = next_status(rec.status, action)
    if nxt is None:
        raise HTTPException(status_code=409, detail="状态不允许该操作")
    is_creator = rec.creator_id == user.id
    if action in ("submit", "withdraw", "resubmit") and not is_creator:
        raise HTTPException(status_code=403, detail="只能处理本人记录")
    if action == "void" and not can_do("void", role):
        raise HTTPException(status_code=403, detail="无权限")
    if action == "void" and is_creator and role not in ("admin", "owner"):
        # 创建者本人也不能作废自己的已入账，只能撤回；作废是管理员动作。
        raise HTTPException(status_code=403, detail="普通成员不能作废")
    ensure_not_settled(db, rec.book_id, rec.occurred_at)
    # 条件 UPDATE：版本号在数据库里比较，并发时只有一个请求能命中（REQ-018）
    res = db.execute(
        update(Record)
        .where(Record.id == rec.id, Record.version == version)
        .values(status=nxt, version=version + 1)
    )
    if res.rowcount != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="该记录已被处理，请刷新")
    db.refresh(rec)
    _audit(db, rec, user.id, action)
    if action == "void" and not is_creator:
        notify(db, rec.book_id, [rec.creator_id], f"{user.username} 作废了你的记录#{rec.id}")
    if rec.direction == "expense":
        db.flush()  # 让预算统计看到新状态
        check_budget_alerts(db, rec.book_id, rec.occurred_at.strftime("%Y-%m"))
    db.commit()
    return _record_out(rec)


@router.post("/records/{record_id}:submit", response_model=RecordOut)
def submit_record(
    record_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """草稿提交 -> 已入账。仅创建者。"""
    return _transition(db, user, record_id, "submit", version)


@router.post("/records/{record_id}:withdraw", response_model=RecordOut)
def withdraw_record(
    record_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """已入账撤回 -> 已撤回。仅创建者。"""
    return _transition(db, user, record_id, "withdraw", version)


@router.post("/records/{record_id}:resubmit", response_model=RecordOut)
def resubmit_record(
    record_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """已撤回修改后重新提交 -> 已入账。仅创建者。"""
    return _transition(db, user, record_id, "resubmit", version)


@router.post("/records/{record_id}:void", response_model=RecordOut)
def void_record(
    record_id: int,
    version: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> RecordOut:
    """已入账作废 -> 已作废。仅管理员/所有者，可处理他人记录。"""
    return _transition(db, user, record_id, "void", version)
