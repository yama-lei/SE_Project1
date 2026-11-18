from __future__ import annotations

import datetime

from pydantic import BaseModel, Field


def yuan_to_cents(value: float) -> int:
    return int(round(value * 100))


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
    amount: float = Field(gt=0, le=1000000.00)
    direction: str = Field(pattern="^(income|expense)$")
    occurred_at: datetime.datetime
    category: str = ""
    txn_no: str | None = None


class RecordOut(BaseModel):
    id: int
    status: str
    version: int
    amount_cents: int
