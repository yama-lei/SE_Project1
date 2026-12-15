"""查询统计模块：组合查询、边界、草稿可见性、已退出标注、统计口径（REQ-011/012/003）。"""
from __future__ import annotations

from helpers import Api


def _setup(client, sessions):
    api = Api(client, sessions)
    owner, bob, dan = api.user(), api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    api.add_member(owner, dan, book)
    api.record(owner, book, "20.00", at="2026-10-01T00:00:00", category="餐饮")
    api.record(owner, book, "30.00", at="2026-10-31T23:59:59", category="交通")
    api.record(owner, book, "100.00", direction="income", at="2026-10-15T12:00:00", category="工资")
    withdrawn_id, v = api.record(owner, book, "50.00", at="2026-10-10T08:00:00", category="餐饮")
    assert client.post(f"/records/{withdrawn_id}:withdraw", params={"version": v},
                       headers=owner.headers).status_code == 200
    api.create(owner, book, "999.00", at="2026-10-12T08:00:00", category="餐饮")  # 草稿
    api.record(dan, book, "8.88", at="2026-10-20T08:00:00", category="餐饮")
    assert client.post(f"/books/{book}/leave", headers=dan.headers).status_code == 200
    return api, owner, bob, dan, book


def test_combined_filters_and_inclusive_bounds(client, sessions):
    _, owner, bob, _, book = _setup(client, sessions)
    url = f"/books/{book}/records"
    # bob 看不到 owner 的草稿；撤回记录与已退出成员的记录仍可见
    total = client.get(url, headers=bob.headers).json()["total"]
    assert total == 5
    assert client.get(url, params={"category": "餐饮"}, headers=bob.headers).json()["total"] == 3
    # 时间两端包含
    one = client.get(url, params={"start": "2026-10-01T00:00:00", "end": "2026-10-01T00:00:00"},
                     headers=bob.headers).json()
    assert one["total"] == 1 and one["items"][0]["amount_cents"] == 2000
    end_edge = client.get(url, params={"start": "2026-10-31T23:59:59", "end": "2026-11-01T00:00:00"},
                          headers=bob.headers).json()
    assert end_edge["total"] == 1 and end_edge["items"][0]["amount_cents"] == 3000
    # 金额两端包含
    amount = client.get(url, params={"min_amount": "20", "max_amount": "30"}, headers=bob.headers).json()
    assert sorted(i["amount_cents"] for i in amount["items"]) == [2000, 3000]
    # 成员过滤：已退出成员的记录仍可按人查询，并标注“已退出”
    dan_uid = _left_member_uid(client, owner, book)
    dan_items = client.get(url, params={"member_id": dan_uid}, headers=bob.headers).json()
    assert dan_items["total"] == 1
    assert dan_items["items"][0]["creator_status"] == "已退出"
    by_status = {i["creator_status"] for i in client.get(url, headers=owner.headers).json()["items"]}
    assert by_status == {"在册", "已退出"}


def test_invalid_ranges_and_empty_result(client, sessions):
    _, owner, bob, _, book = _setup(client, sessions)
    url = f"/books/{book}/records"
    assert client.get(url, params={"start": "2026-11-01T00:00:00", "end": "2026-10-01T00:00:00"},
                      headers=bob.headers).status_code == 422
    assert client.get(url, params={"min_amount": "50", "max_amount": "10"},
                      headers=bob.headers).status_code == 422
    empty = client.get(url, params={"category": "不存在"}, headers=bob.headers).json()
    assert empty["total"] == 0 and empty["items"] == []


def test_owner_sees_own_draft_and_other_book_is_isolated(client, sessions):
    api, owner, bob, _, book = _setup(client, sessions)
    own = client.get(f"/books/{book}/records", headers=owner.headers).json()
    assert any(i["status"] == "draft" for i in own["items"])
    other = api.book(bob, "别人的账本")
    assert client.get(f"/books/{other}/records", headers=owner.headers).status_code == 403


def test_period_stats_follow_counting_rules(client, sessions):
    _, owner, bob, _, book = _setup(client, sessions)
    s = client.get(f"/books/{book}/stats", headers=bob.headers).json()
    # 支出 20 + 30 + 8.88；收入 100；净额 41.12；草稿 999 与撤回 50 不计入
    assert s["expense_cents"] == 5888
    assert s["income_cents"] == 10000
    assert s["net_cents"] == 4112
    assert s["count"] == 4
    assert sum(c["expense_cents"] for c in s["by_category"]) == s["expense_cents"]
    assert sum(m["expense_cents"] + m["income_cents"] for m in s["by_member"]) == s["income_cents"] + s["expense_cents"]
    dan_row = [m for m in s["by_member"] if m["status_label"] == "已退出"]
    assert len(dan_row) == 1 and dan_row[0]["expense_cents"] == 888
    # 期间统计
    part = client.get(f"/books/{book}/stats", params={"start": "2026-10-15T00:00:00",
                      "end": "2026-10-31T23:59:59"}, headers=bob.headers).json()
    assert part["count"] == 3 and part["expense_cents"] == 3888


def _left_member_uid(client, owner, book) -> int:
    members = client.get(f"/books/{book}/members", headers=owner.headers).json()
    return next(m["user_id"] for m in members if m["status_label"] == "已退出")
