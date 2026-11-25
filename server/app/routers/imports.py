from __future__ import annotations

import base64
import binascii
import datetime
from collections.abc import Callable
from dataclasses import dataclass

from fastapi import APIRouter, Depends, HTTPException
from pydantic import BaseModel, Field
from sqlalchemy import and_, select, update
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_current_user
from app.models import ImportBatch, ImportItem, Record, User
from app.services import amount_to_cents, audit, require_action, to_beijing

router = APIRouter(prefix="/books", tags=["import"])

MAX_IMAGES = 9
MAX_IMAGE_BYTES = 10 * 1024 * 1024
_MAGIC: dict[str, tuple[bytes, ...]] = {
    "image/jpeg": (b"\xff\xd8\xff",),
    "image/png": (b"\x89PNG\r\n\x1a\n",),
}


class RecognizedEntry(BaseModel):
    """识别服务返回的一条账目。金额为字符串（元），由本模块按 REQ-015 校验。"""

    amount: str
    direction: str = Field(pattern="^(income|expense)$")
    occurred_at: datetime.datetime
    category: str = ""
    txn_no: str | None = None


class RecognitionError(Exception):
    """单张图片识别失败；只影响该图片。"""


Recognizer = Callable[[bytes, str], list[RecognizedEntry]]
_RECOGNIZER: Recognizer | None = None


def set_recognizer(fn: Recognizer | None) -> None:
    """注入识别服务（真实 OCR 或测试桩）。传 None 恢复为未配置。"""
    global _RECOGNIZER  # pylint: disable=global-statement
    _RECOGNIZER = fn


def _recognize(data: bytes, content_type: str) -> list[RecognizedEntry]:
    if _RECOGNIZER is None:
        raise RecognitionError("识别服务未配置")
    return _RECOGNIZER(data, content_type)


class ImageIn(BaseModel):
    name: str = Field(max_length=255)
    content_type: str = Field(pattern="^image/(jpeg|png)$")
    data_base64: str


class ImportIn(BaseModel):
    images: list[ImageIn] = Field(min_length=1, max_length=MAX_IMAGES)


class ConfirmIn(BaseModel):
    item_ids: list[int] = Field(min_length=1)


@dataclass
class _Decoded:
    name: str
    content_type: str
    data: bytes


def _decode_images(images: list[ImageIn]) -> list[_Decoded]:
    """校验格式、大小与文件头。任一张不合格则整次上传拒绝（REQ-006）。"""
    if not 1 <= len(images) <= MAX_IMAGES:
        raise HTTPException(status_code=422, detail="每次最多上传 9 张图片")
    decoded = []
    for img in images:
        try:
            data = base64.b64decode(img.data_base64, validate=True)
        except (binascii.Error, ValueError):
            raise HTTPException(status_code=422, detail=f"{img.name} 不是有效的 base64") from None
        if len(data) > MAX_IMAGE_BYTES:
            raise HTTPException(status_code=422, detail=f"{img.name} 超过 10 MB")
        if not any(data.startswith(m) for m in _MAGIC[img.content_type]):
            raise HTTPException(status_code=422, detail=f"{img.name} 内容与格式不符")
        decoded.append(_Decoded(img.name, img.content_type, data))
    return decoded


def _duplicate_status(
    db: Session,
    book_id: int,
    amount_cents: int,
    when: datetime.datetime,
    txn_no: str | None,
    seen_txn: set[str],
    seen_minute: set[tuple[int, datetime.datetime]],
) -> tuple[str, str]:
    """判重（REQ-016），只在本账本内进行。返回 (状态, 提示)。

    - 有交易单号：与本账本未作废记录或本批次已出现的单号相同 -> duplicate（跳过）；
    - 无单号：金额相同且发生时间精确到分钟相同 -> suspect（疑似重复，由用户决定）；
    - 金额相同但时间不同不标记。
    """
    if txn_no:
        hit = db.execute(
            select(Record.id)
            .where(Record.book_id == book_id, Record.txn_no == txn_no, Record.status != "voided")
            .limit(1)
        ).first()
        if hit is not None or txn_no in seen_txn:
            return "duplicate", "交易单号已存在，已跳过"
        seen_txn.add(txn_no)
        return "ready", ""

    minute = when.replace(second=0, microsecond=0)
    key = (amount_cents, minute)
    hit = db.execute(
        select(Record.id)
        .where(
            Record.book_id == book_id,
            Record.amount_cents == amount_cents,
            Record.status != "voided",
            Record.occurred_at >= minute,
            Record.occurred_at < minute + datetime.timedelta(minutes=1),
        )
        .limit(1)
    ).first()
    if hit is not None or key in seen_minute:
        seen_minute.add(key)
        return "suspect", "疑似重复：金额与发生时间（精确到分钟）相同"
    seen_minute.add(key)
    return "ready", ""


def _batch_view(db: Session, batch: ImportBatch) -> dict:
    items = db.execute(
        select(ImportItem).where(ImportItem.batch_id == batch.id).order_by(ImportItem.id)
    ).scalars()
    return {
        "batch_id": batch.id,
        "book_id": batch.book_id,
        "uploader_id": batch.uploader_id,
        "items": [
            {
                "id": it.id,
                "image_no": it.image_no,
                "status": it.status,
                "amount_cents": it.amount_cents,
                "direction": it.direction,
                "occurred_at": it.occurred_at.isoformat() if it.occurred_at else None,
                "category": it.category,
                "txn_no": it.txn_no,
                "error": it.error,
                "record_id": it.record_id,
            }
            for it in items
        ],
    }


@router.post("/{book_id}/imports")
def upload_images(
    book_id: int,
    body: ImportIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """上传截图并生成识别条目。需要记账权限（REQ-004）。"""
    require_action(db, book_id, user, "record")
    images = _decode_images(body.images)

    batch = ImportBatch(book_id=book_id, uploader_id=user.id)
    db.add(batch)
    db.flush()
    seen_txn: set[str] = set()
    seen_minute: set[tuple[int, datetime.datetime]] = set()
    for image_no, img in enumerate(images, start=1):
        try:
            entries = _recognize(img.data, img.content_type)
        except RecognitionError as exc:
            db.add(
                ImportItem(
                    batch_id=batch.id, image_no=image_no, status="failed", error=str(exc)
                )
            )
            continue
        for entry in entries:
            try:
                cents = amount_to_cents(entry.amount)
            except HTTPException as exc:
                db.add(
                    ImportItem(
                        batch_id=batch.id, image_no=image_no, status="failed",
                        direction=entry.direction, error=str(exc.detail),
                    )
                )
                continue
            when = to_beijing(entry.occurred_at)
            status, hint = _duplicate_status(
                db, book_id, cents, when, entry.txn_no, seen_txn, seen_minute
            )
            db.add(
                ImportItem(
                    batch_id=batch.id,
                    image_no=image_no,
                    status=status,
                    amount_cents=cents,
                    direction=entry.direction,
                    occurred_at=when,
                    category=entry.category,
                    txn_no=entry.txn_no,
                    error=hint,
                )
            )
    audit(
        db, book_id, user.id, "import", "import_batch", batch.id,
        f"上传 {len(images)} 张截图",
    )
    db.commit()
    return _batch_view(db, batch)


@router.get("/{book_id}/imports/{batch_id}")
def get_batch(
    book_id: int,
    batch_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """查看批次与识别条目。仅上传者本人可查看。"""
    require_action(db, book_id, user, "record")
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.book_id != book_id:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    if batch.uploader_id != user.id:
        raise HTTPException(status_code=403, detail="只能查看本人上传的批次")
    return _batch_view(db, batch)


@router.post("/{book_id}/imports/{batch_id}:confirm")
def confirm_items(
    book_id: int,
    batch_id: int,
    body: ConfirmIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """用户勾选条目加入账本，生成草稿（REQ-006/016）。

    - 仅上传者可确认；重复确认已导入的条目视为幂等跳过；
    - 失败、重复（已跳过）的条目不可导入，整次请求拒绝；
    - 确认时会再次按交易单号判重，避免上传与确认之间出现重复。
    """
    require_action(db, book_id, user, "record")
    batch = db.get(ImportBatch, batch_id)
    if batch is None or batch.book_id != book_id:
        raise HTTPException(status_code=404, detail="导入批次不存在")
    if batch.uploader_id != user.id:
        raise HTTPException(status_code=403, detail="只能确认本人上传的批次")

    items = list(
        db.execute(
            select(ImportItem).where(
                ImportItem.batch_id == batch_id, ImportItem.id.in_(body.item_ids)
            )
        ).scalars()
    )
    if len(items) != len(set(body.item_ids)):
        raise HTTPException(status_code=404, detail="存在不属于该批次的条目")
    blocked = [it.id for it in items if it.status not in ("ready", "suspect", "imported")]
    if blocked:
        raise HTTPException(status_code=409, detail=f"条目 {blocked} 不可导入，请取消勾选")

    created: list[int] = []
    skipped: list[int] = []
    for it in sorted(items, key=lambda x: x.id):
        if it.status == "imported":
            skipped.append(it.id)
            continue
        if it.txn_no and db.execute(
            select(Record.id).where(
                and_(
                    Record.book_id == book_id,
                    Record.txn_no == it.txn_no,
                    Record.status != "voided",
                )
            ).limit(1)
        ).first() is not None:
            it.status = "duplicate"
            it.error = "交易单号已存在，已跳过"
            skipped.append(it.id)
            continue
        rec = Record(
            book_id=book_id,
            creator_id=user.id,
            amount_cents=it.amount_cents,
            direction=it.direction,
            occurred_at=it.occurred_at,
            category=it.category,
            txn_no=it.txn_no,
            status="draft",
            version=0,
        )
        db.add(rec)
        db.flush()
        res = db.execute(
            update(ImportItem)
            .where(ImportItem.id == it.id, ImportItem.status.in_(("ready", "suspect")))
            .values(status="imported", record_id=rec.id)
        )
        if res.rowcount != 1:
            db.rollback()
            raise HTTPException(status_code=409, detail="条目已被处理，请刷新")
        audit(db, book_id, user.id, "create", "record", rec.id, f"截图导入生成草稿#{rec.id}")
        created.append(rec.id)
    db.commit()
    return {"created_record_ids": created, "skipped_item_ids": skipped}
