"""账号模块。REQ-030。"""
from __future__ import annotations

from fastapi import APIRouter, Depends, HTTPException
from sqlalchemy import select
from sqlalchemy.exc import IntegrityError
from sqlalchemy.orm import Session

from app.db import get_db
from app.models import Session as SessionModel, User
from app.schemas import LoginIn, RegisterIn, TokenOut
from app.security import hash_password, new_token, verify_password

router = APIRouter(prefix="/users", tags=["auth"])


@router.post("/register", response_model=TokenOut)
def register(body: RegisterIn, db: Session = Depends(get_db)) -> TokenOut:
    exists = db.execute(
        select(User).where(User.username == body.username)
    ).scalar_one_or_none()
    if exists is not None:
        raise HTTPException(status_code=409, detail="用户名已存在")
    pwd_hash, salt = hash_password(body.password)
    user = User(username=body.username, password_hash=pwd_hash, salt=salt)
    db.add(user)
    try:
        db.flush()
    except IntegrityError:
        # 并发注册同名用户，唯一约束兜底
        db.rollback()
        raise HTTPException(status_code=409, detail="用户名已存在") from None
    token = new_token()
    db.add(SessionModel(user_id=user.id, token=token))
    db.commit()
    return TokenOut(token=token)


@router.post("/login", response_model=TokenOut)
def login(body: LoginIn, db: Session = Depends(get_db)) -> TokenOut:
    """登录。密码错误不透露用户名是否存在，统一 401。"""
    user = db.execute(
        select(User).where(User.username == body.username)
    ).scalar_one_or_none()
    if user is None or not verify_password(body.password, user.salt, user.password_hash):
        raise HTTPException(status_code=401, detail="用户名或密码错误")
    token = new_token()
    db.add(SessionModel(user_id=user.id, token=token))
    db.commit()
    return TokenOut(token=token)
