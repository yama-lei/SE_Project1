"""测试辅助：注册用户、建账本、邀请加入、记账等常用操作。"""
from __future__ import annotations

import itertools
import uuid
from dataclasses import dataclass

from sqlalchemy import select

from app.models import Notification
from app.models import User as UserModel

_seq = itertools.count(1)


@dataclass
class Who:
    uid: int
    headers: dict


class Api:
    def __init__(self, client, sessions):
        self.c = client
        self.sessions = sessions

    def user(self, prefix: str = "u") -> Who:
        name = f"{prefix}{next(_seq)}"
        r = self.c.post("/users/register", json={"username": name, "password": "pw-123456"})
        assert r.status_code == 200, r.text
        headers = {"Authorization": f"Bearer {r.json()['token']}"}
        with self.sessions() as db:
            uid = db.execute(select(UserModel.id).where(UserModel.username == name)).scalar_one()
        return Who(uid, headers)

    def book(self, owner: Who, name: str = "家庭账本") -> int:
        r = self.c.post("/books", json={"name": name}, headers=owner.headers)
        assert r.status_code == 200, r.text
        return r.json()["id"]

    def invite(self, inviter: Who, book_id: int) -> str:
        r = self.c.post(f"/books/{book_id}/invites", headers=inviter.headers)
        assert r.status_code == 200, r.text
        return r.json()["code"]

    def join(self, who: Who, book_id: int, inviter: Who):
        code = self.invite(inviter, book_id)
        return self.c.post("/books/join", params={"code": code}, headers=who.headers)

    def add_member(self, owner: Who, who: Who, book_id: int, role: str | None = None) -> None:
        r = self.join(who, book_id, owner)
        assert r.status_code == 200, r.text
        if role:
            self.set_role(owner, book_id, who.uid, role)

    def set_role(self, owner: Who, book_id: int, target_uid: int, role: str):
        headers = {**owner.headers, "X-Request-ID": str(uuid.uuid4())}
        r = self.c.post(
            f"/books/{book_id}/members/{target_uid}:role", params={"role": role}, headers=headers
        )
        assert r.status_code == 200, r.text
        return r

    def create(self, who: Who, book_id: int, amount: str, direction: str = "expense",
               at: str = "2026-10-05T10:00:00", category: str = "餐饮", txn: str | None = None,
               rid: str | None = None):
        headers = dict(who.headers)
        if rid:
            headers["X-Request-ID"] = rid
        body = {"amount": amount, "direction": direction, "occurred_at": at,
                "category": category, "txn_no": txn}
        return self.c.post(f"/books/{book_id}/records", json=body, headers=headers)

    def record(self, who: Who, book_id: int, amount: str, submit: bool = True, **kw) -> tuple[int, int]:
        """新增并（可选）提交。返回 (record_id, 当前 version)。"""
        r = self.create(who, book_id, amount, **kw)
        assert r.status_code == 200, r.text
        rec_id, version = r.json()["id"], r.json()["version"]
        if submit:
            r = self.c.post(f"/records/{rec_id}:submit", params={"version": version},
                            headers=who.headers)
            assert r.status_code == 200, r.text
            version = r.json()["version"]
        return rec_id, version

    def notes(self, who: Who) -> list[str]:
        r = self.c.get("/notifications/mine", headers=who.headers)
        assert r.status_code == 200, r.text
        return [item["content"] for item in r.json()["items"]]

    def db_notifications(self, uid: int) -> list[str]:
        with self.sessions() as db:
            return list(db.execute(
                select(Notification.content).where(Notification.receiver_id == uid)
            ).scalars())
