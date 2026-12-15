"""储钱目标、操作记录、软件内通知、月末提醒（REQ-019/020/027）。"""
from __future__ import annotations

import datetime

from app.jobs import remind_month_end
from helpers import Api


def test_goal_tracks_spent_and_endured_without_touching_stats(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    assert client.post(f"/books/{book}/goals/2026-10:endured", json={"amount": "5"},
                       headers=bob.headers).status_code == 409   # 未设额度不能记忍住
    r = client.put(f"/books/{book}/goals/2026-10", json={"allowance": "500.00"}, headers=bob.headers)
    assert r.status_code == 200 and r.json()["allowance_cents"] == 50000
    api.record(bob, book, "120.00", at="2026-10-03T10:00:00")
    client.post(f"/books/{book}/goals/2026-10:endured", json={"amount": "20.00"}, headers=bob.headers)
    view = client.post(f"/books/{book}/goals/2026-10:endured", json={"amount": "25.00"},
                       headers=bob.headers).json()
    assert view["spent_cents"] == 12000 and view["remaining_cents"] == 38000
    assert view["endured_cents"] == 4500
    # 忍住金额不进入统计
    stats = client.get(f"/books/{book}/stats", headers=owner.headers).json()
    assert stats["expense_cents"] == 12000
    # 不能给别人设目标：每人只能改自己的
    assert client.get(f"/books/{book}/goals/2026-10", headers=owner.headers).json()["allowance_cents"] is None


def test_month_end_reminder_sent_once_and_only_on_last_day(sessions, client):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    client.put(f"/books/{book}/goals/2026-10", json={"allowance": "500.00"}, headers=bob.headers)
    with sessions() as db:
        assert remind_month_end(db, datetime.date(2026, 10, 30)) == 0
        assert remind_month_end(db, datetime.date(2026, 10, 31)) == 1
        assert remind_month_end(db, datetime.date(2026, 10, 31)) == 0
    assert any("月末小结" in n for n in api.notes(bob))


def test_audit_read_only_and_visible_to_members_only(client, sessions):
    api = Api(client, sessions)
    owner, bob, dan = api.user(), api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    api.add_member(owner, dan, book)
    rid, v = api.record(bob, book, "7.00")
    client.post(f"/records/{rid}:withdraw", params={"version": v}, headers=bob.headers)

    items = client.get(f"/books/{book}/audits", headers=owner.headers).json()["items"]
    actions = [i["action"] for i in items]
    assert {"create_book", "join", "create", "submit", "withdraw"} <= set(actions)
    only_withdraw = client.get(f"/books/{book}/audits", params={"action": "withdraw"},
                               headers=owner.headers).json()["items"]
    assert [i["action"] for i in only_withdraw] == ["withdraw"]
    assert client.get(f"/books/{book}/audits", params={"actor_id": bob.uid},
                      headers=owner.headers).json()["total"] >= 3

    # 只读：没有修改、删除入口
    assert client.delete(f"/books/{book}/audits/1", headers=owner.headers).status_code in (404, 405)
    assert client.put(f"/books/{book}/audits/1", json={}, headers=owner.headers).status_code in (404, 405)

    # 退出后看不到
    assert client.post(f"/books/{book}/leave", headers=dan.headers).status_code == 200
    assert client.get(f"/books/{book}/audits", headers=dan.headers).status_code == 403


def test_notifications_hidden_after_leaving_and_read_marking(client, sessions):
    api = Api(client, sessions)
    owner, dan, bob = api.user(), api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, dan, book)
    api.add_member(owner, bob, book)
    api.set_role(owner, book, dan.uid, "admin")          # dan 收到角色变更通知
    mine = client.get("/notifications/mine", headers=dan.headers).json()
    assert mine["total"] == 1
    nid = mine["items"][0]["id"]
    assert client.post(f"/notifications/{nid}:read", headers=bob.headers).status_code == 404
    assert client.post(f"/notifications/{nid}:read", headers=dan.headers).json()["ok"] is True
    assert client.get("/notifications/mine", params={"unread_only": True},
                      headers=dan.headers).json()["total"] == 0

    assert client.post(f"/books/{book}/leave", headers=dan.headers).status_code == 200
    assert client.get("/notifications/mine", headers=dan.headers).json()["total"] == 0


def test_void_notifies_creator_and_leaver_gets_nothing(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    rid, v = api.record(bob, book, "9.00")
    assert client.post(f"/records/{rid}:void", params={"version": v}, headers=owner.headers).status_code == 200
    assert any("作废了你的记录" in n for n in api.notes(bob))
    # 管理员作废已退出成员的记录：已退出者不再收到通知
    dan_rid, dv = api.record(bob, book, "1.00")
    assert client.post(f"/books/{book}/leave", headers=bob.headers).status_code == 200
    assert client.post(f"/records/{dan_rid}:void", params={"version": dv}, headers=owner.headers).status_code == 200
    assert api.db_notifications(bob.uid).count("你的记录#%d 已作废" % dan_rid) == 0
