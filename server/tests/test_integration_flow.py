"""集成测试：一个三人小账本从建账到月底结算的完整流程。

采用自底向上的集成顺序，每一步都只通过 HTTP 接口驱动，不直接改数据库：

    账号(auth) -> 账本与成员(books) -> 收支记录(records)
      -> 预算(settlements/budgets) -> 查询统计(query)
      -> 结算(settlements) -> 操作记录(audits) -> 通知(notifications)

前一步的输出（token、book_id、record_id/version）就是后一步的输入，
任何一个模块之间的接口对不上，后面的断言都会失败。
"""
from __future__ import annotations

import uuid


def _register(client, name):
    r = client.post("/users/register", json={"username": name, "password": "pw-123456"})
    assert r.status_code == 200, r.text
    r = client.post("/users/login", json={"username": name, "password": "pw-123456"})
    assert r.status_code == 200, r.text
    return {"Authorization": f"Bearer {r.json()['token']}"}


def _post_record(client, headers, book, amount, at, direction="expense", category="餐饮"):
    body = {"amount": amount, "direction": direction, "occurred_at": at, "category": category}
    r = client.post(f"/books/{book}/records", json=body, headers=headers)
    assert r.status_code == 200, r.text
    rec = r.json()
    assert rec["status"] == "draft"
    r = client.post(
        f"/records/{rec['id']}:submit", params={"version": rec["version"]}, headers=headers
    )
    assert r.status_code == 200, r.text
    assert r.json()["status"] == "posted"
    return r.json()


def test_book_lifecycle_from_signup_to_settlement(client):
    # ---- 1. 账号模块：注册 + 登录，错误密码不能登录 ----
    a = _register(client, "alice")
    b = _register(client, "bob")
    c = _register(client, "carol")
    bad = client.post("/users/login", json={"username": "alice", "password": "wrong"})
    assert bad.status_code == 401

    # ---- 2. 账本与成员：建账、邀请码加入、任命管理员 ----
    book = client.post("/books", json={"name": "宿舍账本"}, headers=a).json()["id"]
    for who in (b, c):
        code = client.post(f"/books/{book}/invites", headers=a).json()["code"]
        r = client.post("/books/join", params={"code": code}, headers=who)
        assert r.status_code == 200, r.text
    members = client.get(f"/books/{book}/members", headers=a).json()
    ids = {m["username"]: m["user_id"] for m in members}
    assert set(ids) == {"alice", "bob", "carol"}
    r = client.post(
        f"/books/{book}/members/{ids['bob']}:role",
        params={"role": "admin"},
        headers={**a, "X-Request-ID": str(uuid.uuid4())},
    )
    assert r.status_code == 200, r.text

    # ---- 3. 收支记录：三笔支出 + 一笔收入 ----
    _post_record(client, a, book, "90.00", "2026-10-05T10:00:00")
    carol_rec = _post_record(client, c, book, "10.01", "2026-10-06T10:00:00", category="交通")
    _post_record(client, b, book, "100.00", "2026-10-07T10:00:00", direction="income")

    # ---- 4. 预算：设 120 元，再记一笔把使用率推过 80% ----
    r = client.post(f"/books/{book}/budgets", json={"month": "2026-10", "amount": "120"}, headers=b)
    assert r.status_code == 200, r.text
    _post_record(client, a, book, "0.99", "2026-10-08T10:00:00")
    budget = client.get(f"/books/{book}/budgets/2026-10", headers=c).json()
    assert budget["used_cents"] == 9000 + 1001 + 99
    assert budget["usage_percent"] >= 80

    # ---- 5. 查询统计：组合查询 + 分组合计与总额一致 ----
    r = client.get(f"/books/{book}/records", params={"category": "交通"}, headers=a)
    assert [item["id"] for item in r.json()["items"]] == [carol_rec["id"]]
    st = client.get(
        f"/books/{book}/stats",
        params={"start": "2026-10-01T00:00:00", "end": "2026-10-31T23:59:59"},
        headers=a,
    ).json()
    assert st["expense_cents"] == 10100
    assert st["income_cents"] == 10000
    assert sum(row["expense_cents"] for row in st["by_category"]) == st["expense_cents"]

    # ---- 6. 结算：管理员 bob 发起，三人平摊 101.00 ----
    r = client.post(
        f"/books/{book}/settlements",
        json={"start": "2026-10-01T00:00:00", "end": "2026-10-31T23:59:59"},
        headers={**b, "X-Request-ID": "oct-settle"},
    )
    assert r.status_code == 200, r.text
    res = r.json()
    assert res["total_cents"] == 10100
    assert sum(m["pay_cents"] - m["receive_cents"] for m in res["members"]) == 0
    # 结算后记录被锁定，本人也不能再撤回
    r = client.post(
        f"/records/{carol_rec['id']}:withdraw",
        params={"version": carol_rec["version"] + 1},
        headers=c,
    )
    assert r.status_code == 409

    # ---- 7. 操作记录：上面每一步都留了痕 ----
    actions = {
        item["action"]
        for item in client.get(f"/books/{book}/audits", params={"limit": 200}, headers=a).json()[
            "items"
        ]
    }
    assert {"create", "submit", "change_role"} <= actions
    assert any("settle" in act for act in actions)

    # ---- 8. 通知：carol 收到了预算提醒和结算通知，并能标记已读 ----
    notes = client.get("/notifications/mine", headers=c).json()["items"]
    texts = [n["content"] for n in notes]
    assert any("80%" in t for t in texts)
    assert any("结算" in t for t in texts)
    r = client.post(f"/notifications/{notes[0]['id']}:read", headers=c)
    assert r.status_code == 200
    # 别人的通知不能替他标记
    assert client.post(f"/notifications/{notes[0]['id']}:read", headers=a).status_code in (403, 404)
