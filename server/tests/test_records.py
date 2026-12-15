"""收支记录模块：新增幂等、修改、删除草稿、作废通知、金额规则（REQ-005/007/009/015/017/025）。"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

import pytest
from sqlalchemy import func, select

from app.models import Record
from helpers import Api


def _count_records(sessions, book_id: int) -> int:
    with sessions() as db:
        return db.execute(select(func.count()).select_from(Record).where(Record.book_id == book_id)).scalar_one()


def test_same_request_id_creates_one_record_and_identical_amounts_are_kept(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book_id = api.book(owner)
    rid = str(uuid.uuid4())
    with ThreadPoolExecutor(max_workers=5) as pool:
        codes = list(pool.map(lambda _: api.create(owner, book_id, "9.90", rid=rid).status_code, range(10)))
    assert set(codes) == {200}
    assert _count_records(sessions, book_id) == 1
    # 两笔金额相同、无请求号的独立记账都保存
    api.create(owner, book_id, "9.90")
    api.create(owner, book_id, "9.90")
    assert _count_records(sessions, book_id) == 3


def test_amount_rules_rejected_on_edit(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book_id = api.book(owner)
    rec_id, version = api.record(owner, book_id, "1.00", submit=False)
    for bad in ["", "abc", "0", "-1", "0.001", "1000000.01", "1e3"]:
        r = client.patch(f"/records/{rec_id}", params={"version": version},
                         json={"amount": bad}, headers=owner.headers)
        assert r.status_code == 422, bad
    ok = client.patch(f"/records/{rec_id}", params={"version": version},
                      json={"amount": "1000000.00"}, headers=owner.headers)
    assert ok.status_code == 200 and ok.json()["amount_cents"] == 100000000
    assert ok.json()["version"] == version + 1


def test_creator_edits_draft_and_others_cannot(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    rec_id, version = api.record(bob, book_id, "5.00", submit=False)
    assert client.patch(f"/records/{rec_id}", params={"version": version},
                        json={"amount": "6.00"}, headers=owner.headers).status_code == 403
    r = client.patch(f"/records/{rec_id}", params={"version": version},
                     json={"amount": "6.50", "category": "交通"}, headers=bob.headers)
    assert r.status_code == 200 and r.json()["status"] == "draft"
    # 旧版本号 -> 409
    assert client.patch(f"/records/{rec_id}", params={"version": version},
                        json={"amount": "7.00"}, headers=bob.headers).status_code == 409


def test_delete_only_draft(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book_id = api.book(owner)
    draft_id, v = api.record(owner, book_id, "3.00", submit=False)
    posted_id, pv = api.record(owner, book_id, "4.00")
    assert client.delete(f"/records/{draft_id}", params={"version": v}, headers=owner.headers).json()["ok"]
    assert client.delete(f"/records/{posted_id}", params={"version": pv}, headers=owner.headers).status_code == 409


def test_admin_edit_and_void_notify_creator_but_member_cannot_void(client, sessions):
    api = Api(client, sessions)
    owner, bob, carol = api.user(), api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    api.add_member(owner, carol, book_id, role="admin")
    rec_id, v = api.record(bob, book_id, "20.00")

    # 普通成员（创建者本人）不能作废自己的已入账记录，只能撤回
    assert client.post(f"/records/{rec_id}:void", params={"version": v}, headers=bob.headers).status_code == 403
    # 普通成员不能修改他人已入账记录
    dan = api.user()
    api.add_member(owner, dan, book_id)
    assert client.patch(f"/records/{rec_id}", params={"version": v}, json={"amount": "1.00"},
                        headers=dan.headers).status_code == 403

    # 管理员修改后通知创建者，状态仍为已入账
    r = client.patch(f"/records/{rec_id}", params={"version": v}, json={"amount": "25.00"},
                     headers=carol.headers)
    assert r.status_code == 200 and r.json()["status"] == "posted"
    v = r.json()["version"]
    assert any("修改了你的记录" in n for n in api.notes(bob))

    # 管理员作废后通知创建者
    r = client.post(f"/records/{rec_id}:void", params={"version": v}, headers=carol.headers)
    assert r.status_code == 200 and r.json()["status"] == "voided"
    assert any("作废了你的记录" in n for n in api.notes(bob))

    # 已作废不可修改、不可恢复
    assert client.patch(f"/records/{rec_id}", params={"version": r.json()["version"]},
                        json={"amount": "2.00"}, headers=carol.headers).status_code == 409


def test_concurrent_void_and_withdraw_only_one_wins(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id, role="admin")
    rec_id, v = api.record(bob, book_id, "30.00")

    def void():
        return client.post(f"/records/{rec_id}:void", params={"version": v}, headers=owner.headers).status_code

    def withdraw():
        return client.post(f"/records/{rec_id}:withdraw", params={"version": v}, headers=bob.headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        a = pool.submit(void)
        b = pool.submit(withdraw)
        codes = sorted([a.result(), b.result()])
    assert codes == [200, 409]
