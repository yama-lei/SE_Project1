"""越权防护（REQ-021）：未登录、非成员、已退出成员对各入口一律被拒绝且不泄露数据。"""
from __future__ import annotations

import pytest

from helpers import Api


@pytest.mark.parametrize(
    ("method", "path_tpl", "body"),
    [
        ("get", "/books/{b}", None),
        ("get", "/books/{b}/members", None),
        ("get", "/books/{b}/records", None),
        ("get", "/books/{b}/stats", None),
        ("get", "/books/{b}/budgets/2026-10", None),
        ("post", "/books/{b}/budgets", {"month": "2026-10", "amount": "1.00"}),
        ("post", "/books/{b}/settlements", {"start": "2026-10-01T00:00:00", "end": "2026-10-31T00:00:00"}),
        ("get", "/books/{b}/settlements", None),
        ("post", "/books/{b}/imports", {"images": [{"name": "a.png", "content_type": "image/png",
                                                     "data_base64": "AAAA"}]}),
        ("get", "/books/{b}/goals/2026-10", None),
        ("get", "/books/{b}/audits", None),
        ("get", "/books/{b}/invites", None),
        ("post", "/books/{b}/invites", None),
    ],
)
def test_outsiders_are_rejected(client, sessions, method, path_tpl, body):
    api = Api(client, sessions)
    owner = api.user()
    book = api.book(owner)
    api.record(owner, book, "5.00", at="2026-10-05T10:00:00")
    url = path_tpl.format(b=book)
    body_kw = {"json": body} if body is not None else {}
    assert getattr(client, method)(url, **body_kw).status_code == 401

    outsider = api.user()
    headers = dict(outsider.headers)
    if path_tpl.endswith("settlements"):
        headers["X-Request-ID"] = "r1"
    r = getattr(client, method)(url, headers=headers, **body_kw)
    assert r.status_code in (403, 404), (path_tpl, r.status_code)
    assert "5.00" not in r.text and "500" not in r.text


def test_leaver_cannot_act_with_old_session(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    rid, v = api.record(bob, book, "3.00")
    assert client.post(f"/books/{book}/leave", headers=bob.headers).status_code == 200
    for method, url, kw in [
        ("get", f"/books/{book}/records", {}),
        ("patch", f"/records/{rid}", {"params": {"version": v}, "json": {"amount": "1.00"}}),
        ("post", f"/records/{rid}:withdraw", {"params": {"version": v}}),
        ("delete", f"/records/{rid}", {"params": {"version": v}}),
    ]:
        assert getattr(client, method)(url, headers=bob.headers, **kw).status_code == 403, url
    # 数据未被改动
    still = client.get(f"/books/{book}/records", headers=owner.headers).json()["items"]
    assert still[0]["status"] == "posted" and still[0]["amount_cents"] == 300


def test_no_token_is_401(client):
    assert client.get("/books").status_code == 401
    assert client.get("/notifications/mine").status_code == 401
