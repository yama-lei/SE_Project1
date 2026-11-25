from __future__ import annotations

import datetime
import json
import secrets

from fastapi import APIRouter, Depends, Header, HTTPException
from sqlalchemy import func, select, update
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.deps import get_book_role, get_current_user
from app.models import AuditLog, Book, IdempotencyKey, Invite, Membership, User
from app.perm import ROLE_ADMIN, ROLE_MEMBER, ROLE_OWNER, can_do
from app.schemas import BookIn, BookOut
from app.services import notify, require_action, require_book, require_member

router = APIRouter(prefix="/books", tags=["books"])


def _audit(db: Session, book_id: int, actor_id: int, action: str, summary: str) -> None:
    db.add(
        AuditLog(
            book_id=book_id,
            actor_id=actor_id,
            action=action,
            target_type="book",
            target_id=book_id,
            summary=summary,
        )
    )


@router.post("", response_model=BookOut)
def create_book(
    body: BookIn,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> BookOut:
    """创建账本，创建者成为唯一 owner。REQ-001。"""
    book = Book(name=body.name.strip(), owner_id=user.id)
    if not book.name:
        raise HTTPException(status_code=422, detail="账本名称不能为空")
    db.add(book)
    db.flush()
    db.add(
        Membership(user_id=user.id, book_id=book.id, role=ROLE_OWNER, active=True)
    )
    _audit(db, book.id, user.id, "create_book", f"创建账本 {book.name}")
    db.commit()
    return BookOut(id=book.id, name=book.name)


@router.get("")
def list_books(
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """我参与的账本及我在其中的角色，只含有效成员关系。REQ-001/004。"""
    rows = db.execute(
        select(Book, Membership.role)
        .join(Membership, Membership.book_id == Book.id)
        .where(Membership.user_id == user.id, Membership.active.is_(True))
        .order_by(Book.id)
    ).all()
    return [{"id": b.id, "name": b.name, "role": role} for b, role in rows]


@router.get("/{book_id}")
def get_book(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """账本概览：名称、所有者、我的角色、有效成员数。非有效成员 403。REQ-001/021。"""
    book = require_book(db, book_id)
    role = require_member(db, book_id, user)
    count = db.execute(
        select(func.count())
        .select_from(Membership)
        .where(Membership.book_id == book_id, Membership.active.is_(True))
    ).scalar_one()
    return {
        "id": book.id,
        "name": book.name,
        "owner_id": book.owner_id,
        "my_role": role,
        "member_count": count,
        "created_at": book.created_at.isoformat(),
    }


@router.get("/{book_id}/members")
def list_members(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """成员列表。已退出成员保留并标注“已退出”，历史记录不受影响。REQ-003/024。"""
    require_member(db, book_id, user)
    rows = db.execute(
        select(Membership, User.username)
        .join(User, User.id == Membership.user_id)
        .where(Membership.book_id == book_id)
        .order_by(Membership.id)
    ).all()
    return [
        {
            "user_id": m.user_id,
            "username": name,
            "role": m.role,
            "active": m.active,
            "status_label": "在册" if m.active else "已退出",
        }
        for m, name in rows
    ]


@router.get("/{book_id}/invites")
def list_invites(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> list[dict]:
    """邀请码列表（含已过期标记），仅管理员及以上。REQ-002。"""
    require_action(db, book_id, user, "invite")
    now = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    rows = db.execute(
        select(Invite).where(Invite.book_id == book_id).order_by(Invite.id.desc())
    ).scalars()
    return [
        {
            "code": inv.code,
            "creator_id": inv.creator_id,
            "expires_at": inv.expires_at.isoformat(),
            "expired": now > inv.expires_at,
        }
        for inv in rows
    ]


@router.post("/{book_id}/invites")
def create_invite(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """生成邀请码。仅 admin/owner，默认 7 天有效。REQ-002。"""
    if db.get(Book, book_id) is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    role = get_book_role(book_id, user, db)
    if not can_do("invite", role):
        raise HTTPException(status_code=403, detail="无权限")
    code = secrets.token_urlsafe(8)
    expires = datetime.datetime.now(datetime.timezone.utc) + datetime.timedelta(days=7)
    db.add(Invite(book_id=book_id, code=code, creator_id=user.id, expires_at=expires))
    _audit(db, book_id, user.id, "invite", f"生成邀请码 {code}")
    db.commit()
    return {"code": code, "expires_at": expires.isoformat()}


@router.post("/join")
def join_book(
    code: str,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """凭邀请码加入。过期码拒绝；已是成员则幂等返回。REQ-002/017。"""
    invite = db.execute(
        select(Invite).where(Invite.code == code)
    ).scalar_one_or_none()
    if invite is None:
        raise HTTPException(status_code=404, detail="邀请码不存在")

    now = datetime.datetime.now(datetime.timezone.utc)
    expires = invite.expires_at
    if expires.tzinfo is None:
        # SQLite 读回 naive 时间，按 UTC 解释
        expires = expires.replace(tzinfo=datetime.timezone.utc)
    if now > expires:
        raise HTTPException(status_code=410, detail="邀请码已过期")

    existing = db.execute(
        select(Membership).where(
            Membership.user_id == user.id,
            Membership.book_id == invite.book_id,
        )
    ).scalar_one_or_none()
    if existing is not None and existing.active:
        return {"book_id": invite.book_id, "role": existing.role, "joined": False}

    try:
        if existing is None:
            db.add(
                Membership(
                    user_id=user.id,
                    book_id=invite.book_id,
                    role=ROLE_MEMBER,
                    active=True,
                )
            )
        else:
            # 曾退出后重新加入：复活同一行，保持 (user_id, book_id) 唯一
            existing.active = True
            existing.role = ROLE_MEMBER
        _audit(db, invite.book_id, user.id, "join", f"凭邀请码加入 {code}")
        db.commit()
    except IntegrityError:
        # 并发重复加入撞唯一约束：回滚后按幂等命中返回
        db.rollback()
        m = db.execute(
            select(Membership).where(
                Membership.user_id == user.id,
                Membership.book_id == invite.book_id,
            )
        ).scalar_one()
        return {"book_id": invite.book_id, "role": m.role, "joined": False}

    return {"book_id": invite.book_id, "role": ROLE_MEMBER, "joined": True}

    

@router.post("/{book_id}/leave")
def leave_book(
    book_id: int,
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """退出账本。owner 必须先转让；历史记录保留。REQ-003。"""
    if db.get(Book, book_id) is None:
        raise HTTPException(status_code=404, detail="账本不存在")
    role = get_book_role(book_id, user, db)
    if role is None:
        raise HTTPException(status_code=403, detail="无权限")
    if role == ROLE_OWNER:
        raise HTTPException(status_code=409, detail="所有者须先转让才能退出")
    membership = db.execute(
        select(Membership).where(
            Membership.book_id == book_id, Membership.user_id == user.id
        )
    ).scalar_one()
    membership.active = False
    _audit(db, book_id, user.id, "leave", "退出账本")
    db.commit()
    return {"ok": True}


@router.post("/{book_id}/members/{target_id}:role")
def change_role(
    book_id: int,
    target_id: int,
    role: str,
    x_request_id: str = Header(default=""),
    user: User = Depends(get_current_user),
    db: Session = Depends(get_db),
) -> dict:
    """任免管理员 / 转让所有权。仅 owner。REQ-024，幂等见 REQ-017。"""
    if role not in (ROLE_ADMIN, ROLE_MEMBER, ROLE_OWNER):
        raise HTTPException(status_code=422, detail="role 只能是 admin/member/owner")
    if db.get(Book, book_id) is None:
        raise HTTPException(status_code=404, detail="账本不存在")

    # 幂等：同一用户 + 同一 X-Request-ID 直接返回上次结果，不重做。
    # 相同 key 带不同内容也不覆盖原结果，满足 REQ-017。
    rid = (x_request_id or "").strip()
    idem_key = f"change_role:{user.id}:{rid}" if rid else ""
    if idem_key:
        hit = db.get(IdempotencyKey, idem_key)
        if hit is not None:
            return json.loads(hit.response_json)

    def _remember(resp: dict) -> dict:
        if not idem_key:
            return resp
        try:
            db.add(
                IdempotencyKey(
                    request_id=idem_key,
                    user_id=user.id,
                    response_json=json.dumps(resp),
                )
            )
            db.commit()
        except IntegrityError:
            # 并发带同一 key 重试：别人先落库，返回已存结果
            db.rollback()
            stored = db.get(IdempotencyKey, idem_key)
            if stored is not None:
                return json.loads(stored.response_json)
        return resp

    my_role = get_book_role(book_id, user, db)
    if not can_do("manage_role", my_role):
        raise HTTPException(status_code=403, detail="无权限")
    if target_id == user.id:
        raise HTTPException(status_code=409, detail="不能修改自己的角色")
    if db.get(User, target_id) is None:
        raise HTTPException(status_code=404, detail="用户不存在")
    target_m = db.execute(
        select(Membership).where(
            Membership.book_id == book_id,
            Membership.user_id == target_id,
            Membership.active.is_(True),
        )
    ).scalar_one_or_none()
    if target_m is None:
        raise HTTPException(status_code=404, detail="目标不是本账本有效成员")

    if role in (ROLE_ADMIN, ROLE_MEMBER):
        # 任免管理员：member <-> admin
        if target_m.role == ROLE_OWNER:
            raise HTTPException(
                status_code=409, detail="所有者不能直接降级，请先转让所有权"
            )
        if target_m.role == role:
            return _remember(
                {
                    "ok": True,
                    "book_id": book_id,
                    "target_id": target_id,
                    "role": role,
                    "idempotent": True,
                }
            )
        target_m.role = role
        _audit(db, book_id, user.id, "change_role", f"设置成员 {target_id} 为 {role}")
        notify(db, book_id, [target_id], f"你在本账本的角色已变更为 {role}")
        try:
            db.commit()
        except IntegrityError:
            db.rollback()
            raise HTTPException(status_code=409, detail="角色变更冲突，请刷新重试")
        return _remember(
            {
                "ok": True,
                "book_id": book_id,
                "target_id": target_id,
                "role": role,
                "idempotent": False,
            }
        )

    # role == ROLE_OWNER：转让所有权，原 owner 降为 admin
    if target_m.role == ROLE_OWNER:
        raise HTTPException(status_code=409, detail="目标已经是所有者")
    # 原子守卫：只有当前 Book.owner_id 仍是我才能转走。
    # 并发两次转给不同人时，只有一个 UPDATE 能命中，另一个 rowcount=0 而失败。
    guard = db.execute(
        update(Book)
        .where(Book.id == book_id, Book.owner_id == user.id)
        .values(owner_id=target_id)
    )
    if guard.rowcount == 0:
        raise HTTPException(status_code=409, detail="所有权已被转移，请刷新")
    my_m = db.execute(
        select(Membership).where(
            Membership.book_id == book_id,
            Membership.user_id == user.id,
            Membership.active.is_(True),
        )
    ).scalar_one_or_none()
    if my_m is None or my_m.role != ROLE_OWNER:
        db.rollback()
        raise HTTPException(status_code=409, detail="所有权已被转移，请刷新")
    my_m.role = ROLE_ADMIN
    target_m.role = ROLE_OWNER
    owners = (
        db.execute(
            select(Membership).where(
                Membership.book_id == book_id,
                Membership.active.is_(True),
                Membership.role == ROLE_OWNER,
            )
        )
        .scalars()
        .all()
    )
    if len(owners) != 1:
        db.rollback()
        raise HTTPException(status_code=409, detail="所有者数量异常，已回滚")
    _audit(db, book_id, user.id, "transfer", f"所有权转给成员 {target_id}")
    notify(db, book_id, [target_id], "你已成为本账本的所有者")
    try:
        db.commit()
    except IntegrityError:
        db.rollback()
        raise HTTPException(status_code=409, detail="转让冲突，请刷新重试")
    return _remember(
        {
            "ok": True,
            "book_id": book_id,
            "target_id": target_id,
            "role": ROLE_OWNER,
            "idempotent": False,
        }
    )
