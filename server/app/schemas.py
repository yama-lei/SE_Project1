from __future__ import annotations

import datetime

from pydantic import BaseModel, Field


class RegisterIn(BaseModel):
    username: str = Field(min_length=1, max_length=64)
    password: str = Field(min_length=1, max_length=128)


class LoginIn(BaseModel):
    username: str
    password: str


class TokenOut(BaseModel):
    token: str


class BookIn(BaseModel):
    name: str = Field(min_length=1, max_length=128)


class BookOut(BaseModel):
    id: int
    name: str


class RecordIn(BaseModel):
    amount: str  # 元，字符串，如 "12.34"；由 services.amount_to_cents 按 REQ-015 校验
    direction: str = Field(pattern="^(income|expense)$")
    occurred_at: datetime.datetime
    category: str = ""
    txn_no: str | None = None


class RecordOut(BaseModel):
    id: int
    status: str
    version: int
    amount_cents: int
