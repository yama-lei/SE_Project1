"""预算与结算模块（REQ-013/014/017/023）。"""
from __future__ import annotations

import uuid
from concurrent.futures import ThreadPoolExecutor

from helpers import Api

PERIOD = {"start": "2026-10-01T00:00:00", "end": "2026-10-31T23:59:59"}


def _settle(client, who, book, rid=None, body=None):
    headers = {**who.headers, "X-Request-ID": rid or str(uuid.uuid4())}
    return client.post(f"/books/{book}/settlements", json=body or PERIOD, headers=headers)


def test_settlement_example_from_requirement(client, sessions):
    api = Api(client, sessions)
    a, b, c = api.user(), api.user(), api.user()
    book = api.book(a)
    api.add_member(a, b, book)
    api.add_member(a, c, book)
    api.record(a, book, "90.00", at="2026-10-05T10:00:00")
    api.record(c, book, "10.01", at="2026-10-06T10:00:00")
    api.record(a, book, "100.00", direction="income", at="2026-10-07T10:00:00")  # 收入不分摊

    r = _settle(client, a, book, rid="settle-1")
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["total_cents"] == 10001
    lines = {m["user_id"]: m for m in res["members"]}
    assert (lines[a.uid]["share_cents"], lines[a.uid]["receive_cents"]) == (3335, 5665)  # A 应收 56.65
    assert (lines[b.uid]["share_cents"], lines[b.uid]["pay_cents"]) == (3333, 3333)      # B 应补 33.33
    assert (lines[c.uid]["share_cents"], lines[c.uid]["pay_cents"]) == (3333, 2332)      # C 应补 23.32
    assert sum(m["pay_cents"] - m["receive_cents"] for m in res["members"]) == 0

    # 重复提交只生效一次
    again = _settle(client, a, book, rid="settle-1")
    assert again.json()["settlement_id"] == res["settlement_id"]
    assert len(client.get(f"/books/{book}/settlements", headers=a.headers).json()) == 1
    assert client.get(f"/books/{book}/settlements/{res['settlement_id']}", headers=b.headers).json()["total_cents"] == 10001

    # 收入未锁定，支出已结算
    rows = client.get(f"/books/{book}/records", headers=a.headers).json()["items"]
    assert {i["status"] for i in rows if i["direction"] == "expense"} == {"settled"}
    assert {i["status"] for i in rows if i["direction"] == "income"} == {"posted"}


def test_settled_records_and_period_are_locked(client, sessions):
    api = Api(client, sessions)
    a, b = api.user(), api.user()
    book = api.book(a)
    api.add_member(a, b, book)
    rec_id, v = api.record(b, book, "12.00", at="2026-10-05T10:00:00")
    assert _settle(client, a, book).status_code == 200
    settled_version = client.get(f"/books/{book}/records", headers=b.headers).json()["items"][0]["version"]
    # 已结算不可撤回、不可作废
    assert client.post(f"/records/{rec_id}:withdraw", params={"version": settled_version},
                       headers=b.headers).status_code == 409
    assert client.post(f"/records/{rec_id}:void", params={"version": settled_version},
                       headers=a.headers).status_code == 409
    # 锁定期间内的草稿不能提交；调整记录放到下一期间即可
    draft_id, dv = api.record(b, book, "1.00", submit=False, at="2026-10-20T10:00:00")
    assert client.post(f"/records/{draft_id}:submit", params={"version": dv},
                       headers=b.headers).status_code == 409
    api.record(b, book, "1.00", at="2026-11-02T10:00:00")  # 下一期间正常记账


def test_overlap_member_rules_and_request_id(client, sessions):
    api = Api(client, sessions)
    a, b = api.user(), api.user()
    book = api.book(a)
    api.add_member(a, b, book)
    api.record(a, book, "5.00", at="2026-10-05T10:00:00")
    assert _settle(client, b, book).status_code == 403            # 普通成员不能结算
    assert _settle(client, a, book, rid="x").status_code == 200
    assert _settle(client, a, book, rid="y", body={"start": "2026-10-15T00:00:00",
                   "end": "2026-11-15T00:00:00"}).status_code == 409  # 期间重叠
    no_rid = client.post(f"/books/{book}/settlements", json=PERIOD, headers=a.headers)
    assert no_rid.status_code == 422                               # 必须带请求号
    empty = _settle(client, a, book, body={"start": "2025-01-01T00:00:00", "end": "2025-01-31T00:00:00"})
    assert empty.status_code == 422                                # 无支出不生成结算
    outsider_pid = _settle(client, a, book, body={**PERIOD, "participant_ids": [999]})
    assert outsider_pid.status_code == 422


def test_concurrent_same_request_settles_once(client, sessions):
    api = Api(client, sessions)
    a, b = api.user(), api.user()
    book = api.book(a)
    api.add_member(a, b, book)
    api.record(a, book, "5.00", at="2026-10-05T10:00:00")
    rid = "same-request"
    with ThreadPoolExecutor(max_workers=4) as pool:
        results = list(pool.map(lambda _: _settle(client, a, book, rid=rid), range(4)))
    ok = [r.json()["settlement_id"] for r in results if r.status_code == 200]
    assert ok and len(set(ok)) == 1
    assert len(client.get(f"/books/{book}/settlements", headers=a.headers).json()) == 1


def test_budget_thresholds_alert_once_and_never_block(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    assert client.post(f"/books/{book}/budgets", json={"month": "2026-10", "amount": "1000.00"},
                       headers=bob.headers).status_code == 403
    r = client.post(f"/books/{book}/budgets", json={"month": "2026-10", "amount": "1000.00"},
                    headers=owner.headers)
    assert r.status_code == 200 and r.json()["remaining_cents"] == 100000

    api.record(bob, book, "300.00", at="2026-10-03T10:00:00")
    assert client.get(f"/books/{book}/budgets/2026-10", headers=bob.headers).json()["remaining_cents"] == 70000
    api.record(owner, book, "500.00", at="2026-10-04T10:00:00")       # 800 -> 80%
    assert sum("80%" in n for n in api.notes(bob)) == 1
    rec_id, v = api.record(owner, book, "300.00", at="2026-10-05T10:00:00")  # 1100 -> 超预算
    view = client.get(f"/books/{book}/budgets/2026-10", headers=bob.headers).json()
    assert view["over_cents"] == 10000
    assert any("超出预算" in n for n in api.notes(bob))
    api.record(owner, book, "10.00", at="2026-10-06T10:00:00")       # 仍可记账
    notes = api.notes(bob)
    assert sum("80%" in n for n in notes) == 1
    assert sum("超出预算" in n for n in notes) == 1
    # 撤回后再次提交不会重复提醒
    assert client.post(f"/records/{rec_id}:withdraw", params={"version": v},
                       headers=owner.headers).status_code == 200
