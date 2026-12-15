"""账号与账本成员模块：邀请、加入、退出、角色、所有权转让（REQ-001～004、REQ-024）。"""
from __future__ import annotations

import datetime
from concurrent.futures import ThreadPoolExecutor

from sqlalchemy import func, select

from app.models import Invite, Membership
from helpers import Api


def _owners(sessions, book_id: int) -> list[int]:
    with sessions() as db:
        return list(db.execute(
            select(Membership.user_id).where(
                Membership.book_id == book_id,
                Membership.role == "owner",
                Membership.active.is_(True),
            )
        ).scalars())


def test_create_book_makes_creator_owner(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book_id = api.book(owner, "同名")
    api.book(owner, "同名")  # REQ-001：同名账本互相独立
    r = client.get(f"/books/{book_id}", headers=owner.headers)
    assert r.status_code == 200
    assert r.json()["my_role"] == "owner"
    assert r.json()["member_count"] == 1
    assert [b["role"] for b in client.get("/books", headers=owner.headers).json()] == ["owner", "owner"]


def test_invite_valid_within_7_days_and_repeat_join_keeps_one_membership(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    code = api.invite(owner, book_id)
    first = client.post("/books/join", params={"code": code}, headers=bob.headers)
    again = client.post("/books/join", params={"code": code}, headers=bob.headers)
    assert first.json()["joined"] is True and first.json()["role"] == "member"
    assert again.status_code == 200 and again.json()["joined"] is False
    with sessions() as db:
        n = db.execute(select(func.count()).select_from(Membership).where(
            Membership.book_id == book_id, Membership.user_id == bob.uid)).scalar_one()
    assert n == 1


def test_invite_expires_after_7_days(client, sessions):
    api = Api(client, sessions)
    owner, late = api.user(), api.user()
    book_id = api.book(owner)
    code = api.invite(owner, book_id)
    with sessions() as db:
        inv = db.execute(select(Invite).where(Invite.code == code)).scalar_one()
        inv.expires_at = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None) - datetime.timedelta(seconds=1)
        db.commit()
    r = client.post("/books/join", params={"code": code}, headers=late.headers)
    assert r.status_code == 410
    assert client.post("/books/join", params={"code": "no-such"}, headers=late.headers).status_code == 404


def test_member_cannot_invite_and_owner_cannot_leave(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    assert client.post(f"/books/{book_id}/invites", headers=bob.headers).status_code == 403
    assert client.post(f"/books/{book_id}/leave", headers=owner.headers).status_code == 409


def test_transfer_keeps_exactly_one_owner(client, sessions):
    api = Api(client, sessions)
    owner, bob, outsider = api.user(), api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    assert api.set_role(owner, book_id, bob.uid, "owner").json()["role"] == "owner"
    assert _owners(sessions, book_id) == [bob.uid]
    # 原所有者降为管理员，仍可退出
    assert client.get(f"/books/{book_id}", headers=owner.headers).json()["my_role"] == "admin"
    # 转给非成员被拒绝
    r = client.post(f"/books/{book_id}/members/{outsider.uid}:role", params={"role": "owner"},
                    headers=bob.headers)
    assert r.status_code == 404
    assert _owners(sessions, book_id) == [bob.uid]


def test_concurrent_transfers_leave_exactly_one_owner(client, sessions):
    api = Api(client, sessions)
    owner, bob, carol = api.user(), api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    api.add_member(owner, carol, book_id)

    def transfer(target):
        return client.post(f"/books/{book_id}/members/{target.uid}:role",
                           params={"role": "owner"}, headers=owner.headers).status_code

    with ThreadPoolExecutor(max_workers=2) as pool:
        codes = sorted(pool.map(transfer, [bob, carol]))
    # 先到的转让成功；后到的要么因所有权已变更 409，要么因已不是所有者 403
    assert codes[0] == 200 and codes[1] in (403, 409)
    assert len(_owners(sessions, book_id)) == 1


def test_leaver_gets_403_and_history_is_kept(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    rec_id, _ = api.record(bob, book_id, "12.30")
    assert client.post(f"/books/{book_id}/leave", headers=bob.headers).json() == {"ok": True}

    # 旧页面请求一律 403
    assert client.get(f"/books/{book_id}", headers=bob.headers).status_code == 403
    assert client.get(f"/books/{book_id}/members", headers=bob.headers).status_code == 403
    assert client.post(f"/books/{book_id}/records", headers=bob.headers,
                       json={"amount": "1", "direction": "expense", "occurred_at": "2026-10-05T10:00:00"}
                       ).status_code == 403
    assert client.post(f"/records/{rec_id}:withdraw", params={"version": 1},
                       headers=bob.headers).status_code == 403
    # 成员列表保留并标注已退出
    members = {m["user_id"]: m for m in client.get(f"/books/{book_id}/members", headers=owner.headers).json()}
    assert members[bob.uid]["status_label"] == "已退出"
    # 旧邀请码加入 -> 重新加入后角色为普通成员（同一条关系被复活）
    api.add_member(owner, bob, book_id)
    assert client.get(f"/books/{book_id}", headers=bob.headers).json()["my_role"] == "member"


def test_member_list_and_book_list_for_members(client, sessions):
    api = Api(client, sessions)
    owner, bob, outsider = api.user(), api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id, role="admin")
    members = client.get(f"/books/{book_id}/members", headers=bob.headers).json()
    assert {m["user_id"]: m["role"] for m in members} == {owner.uid: "owner", bob.uid: "admin"}
    assert client.get(f"/books/{book_id}/members", headers=outsider.headers).status_code == 403
    assert client.get("/books", headers=outsider.headers).json() == []
    assert client.get(f"/books/{book_id}/invites", headers=bob.headers).status_code == 200
    invites = client.get(f"/books/{book_id}/invites", headers=owner.headers).json()
    assert invites and invites[0]["expired"] is False


def test_role_change_notifies_target(client, sessions):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book_id = api.book(owner)
    api.add_member(owner, bob, book_id)
    api.set_role(owner, book_id, bob.uid, "admin")
    assert any("admin" in n for n in api.notes(bob))  # REQ-020：角色变更通知目标成员
    # 管理员不能任免
    carol = api.user()
    api.add_member(owner, carol, book_id)
    api.set_role(owner, book_id, carol.uid, "admin")
    r = client.post(f"/books/{book_id}/members/{owner.uid}:role", params={"role": "member"},
                    headers=carol.headers)
    assert r.status_code == 403
