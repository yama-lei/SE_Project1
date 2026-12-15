"""实验四修复的缺陷对应的回归测试。每个用例在修复前都会失败。"""
from __future__ import annotations

import uuid

from sqlalchemy import select, update

import app.routers.records as records_mod
from app.models import Membership, Record
from helpers import Api


def test_amount_with_three_decimals_is_rejected(client, sessions):
    """缺陷 1：金额用 float 接收，1.005 被静默存成 1.00。"""
    api = Api(client, sessions)
    a = api.user()
    book = api.book(a)
    assert api.create(a, book, "1.005").status_code == 422
    assert api.create(a, book, "12.34").json()["amount_cents"] == 1234


def test_occurred_at_with_timezone_is_converted(client, sessions):
    """缺陷 2：带时区的发生时间没有换算成北京时间。"""
    api = Api(client, sessions)
    a = api.user()
    book = api.book(a)
    r = api.create(a, book, "1.00", at="2026-10-31T23:30:00+00:00")
    with sessions() as db:
        stored = db.get(Record, r.json()["id"]).occurred_at
    assert stored.isoformat() == "2026-11-01T07:30:00"  # 跨了月份


def test_huge_amount_and_extreme_time_return_422_not_500(client, sessions):
    """缺陷 3、4（模糊测试发现）：超长数字串、极端时间、0000 年月份都会 500。"""
    api = Api(client, sessions)
    a = api.user()
    book = api.book(a)
    q = client.get(f"/books/{book}/records", params={"min_amount": "1" * 4301}, headers=a.headers)
    assert q.status_code == 422
    q = client.get(
        f"/books/{book}/records", params={"start": "0001-01-01T00:00:00+00:01"}, headers=a.headers
    )
    assert q.status_code == 422
    for month in ("0000-01", "9999-12"):
        r = client.post(f"/books/{book}/budgets", json={"month": month, "amount": "1"},
                        headers=a.headers)
        assert r.status_code == 422, month


def test_transition_checks_version_in_database(client, sessions, monkeypatch):
    """缺陷 5：状态转换先读后写。

    在“版本检查通过之后、写入之前”的窗口里，用另一个连接把版本号改掉，
    模拟并发请求抢先一步。修复前两边都会成功，修复后这边必须 409。
    """
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book, role="admin")
    rec_id, v = api.record(bob, book, "30.00")

    real_check = records_mod.ensure_not_settled

    def racing_check(db, book_id, when):
        real_check(db, book_id, when)
        with sessions() as other:  # 另一个请求在这时把记录撤回了
            other.execute(
                update(Record).where(Record.id == rec_id)
                .values(status="withdrawn", version=Record.version + 1)
            )
            other.commit()

    monkeypatch.setattr(records_mod, "ensure_not_settled", racing_check)
    r = client.post(f"/records/{rec_id}:void", params={"version": v}, headers=owner.headers)
    assert r.status_code == 409
    with sessions() as db:
        assert db.get(Record, rec_id).status == "withdrawn"


def test_transfer_leaves_exactly_one_owner(client, sessions):
    """缺陷 6：转让后的“恰好一名所有者”检查之前读不到未 flush 的修改。"""
    api = Api(client, sessions)
    a, b = api.user(), api.user()
    book = api.book(a)
    api.add_member(a, b, book)
    r = client.post(
        f"/books/{book}/members/{b.uid}:role",
        params={"role": "owner"},
        headers={**a.headers, "X-Request-ID": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.text
    with sessions() as db:
        owners = db.execute(
            select(Membership.user_id).where(
                Membership.book_id == book, Membership.role == "owner"
            )
        ).scalars().all()
    assert owners == [b.uid]
