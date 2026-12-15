"""截图导入模块：格式/大小/张数、单图失败隔离、判重、确认生成草稿（REQ-006/015/016）。"""
from __future__ import annotations

import base64
import datetime

import pytest

from app.routers import imports as imports_mod
from app.routers.imports import RecognitionError, RecognizedEntry
from helpers import Api

PNG = b"\x89PNG\r\n\x1a\n" + b"\x00" * 16
JPG = b"\xff\xd8\xff\xe0" + b"\x00" * 16


def _img(name: str, data: bytes = PNG, ct: str = "image/png") -> dict:
    return {"name": name, "content_type": ct, "data_base64": base64.b64encode(data).decode()}


def _entry(amount, at, txn=None, direction="expense") -> RecognizedEntry:
    return RecognizedEntry(amount=amount, direction=direction,
                           occurred_at=datetime.datetime.fromisoformat(at), category="餐饮", txn_no=txn)


@pytest.fixture()
def fake_ocr():
    """按图片末尾标签返回不同识别结果：A 三条账目；B 模糊失败；C 一条重复单号。"""
    def recognize(data: bytes, _ct: str):
        tag = data[-1:]
        if tag == b"A":
            return [_entry("12.34", "2026-10-05T10:00:00", txn="T-1"),
                    _entry("56.00", "2026-10-06T09:30:10"),
                    _entry("0.001", "2026-10-07T09:00:00")]
        if tag == b"B":
            raise RecognitionError("图片模糊，无法识别")
        if tag == b"C":
            return [_entry("12.34", "2026-10-09T10:00:00", txn="T-1")]
        return []
    imports_mod.set_recognizer(recognize)
    yield recognize
    imports_mod.set_recognizer(None)


def _upload(client, who, book, images):
    return client.post(f"/books/{book}/imports", json={"images": images}, headers=who.headers)


def test_upload_limits_and_formats_rejected(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book = api.book(owner)
    assert _upload(client, owner, book, [_img("a.gif", b"GIF89a" + b"0" * 10, "image/gif")]).status_code == 422
    assert _upload(client, owner, book, [_img("a.png", JPG)]).status_code == 422          # 内容与格式不符
    assert _upload(client, owner, book, [_img(f"{i}.png") for i in range(10)]).status_code == 422
    big = PNG + b"0" * (10 * 1024 * 1024)                                                   # 超过 10 MB
    assert _upload(client, owner, book, [_img("big.png", big)]).status_code == 422


def test_unconfigured_recognizer_fails_per_image(client, sessions):
    api = Api(client, sessions)
    owner = api.user()
    book = api.book(owner)
    r = _upload(client, owner, book, [_img("a.png")])
    assert r.status_code == 200
    item = r.json()["items"]
    assert item == [] or all(i["status"] == "failed" for i in item)


def test_items_are_per_image_and_dedupe_by_txn_and_minute(client, sessions, fake_ocr):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    r = _upload(client, bob, book, [_img("a.png", PNG + b"A"), _img("b.png", PNG + b"B")])
    assert r.status_code == 200
    items = r.json()["items"]
    assert [i["status"] for i in items] == ["ready", "ready", "failed", "failed"]
    assert items[2]["error"]                       # 金额 0.001 不合法，只提示该条
    assert items[3]["image_no"] == 2 and "模糊" in items[3]["error"]   # 图片 B 失败不影响图片 A
    batch_id = r.json()["batch_id"]

    # 确认：生成草稿；重复确认已导入的条目视为幂等跳过
    ids = [items[0]["id"], items[1]["id"]]
    ok = client.post(f"/books/{book}/imports/{batch_id}:confirm", json={"item_ids": ids}, headers=bob.headers)
    assert ok.status_code == 200 and len(ok.json()["created_record_ids"]) == 2
    again = client.post(f"/books/{book}/imports/{batch_id}:confirm", json={"item_ids": ids}, headers=bob.headers)
    assert again.json()["created_record_ids"] == [] and len(again.json()["skipped_item_ids"]) == 2
    # 失败条目不能导入
    assert client.post(f"/books/{book}/imports/{batch_id}:confirm", json={"item_ids": [items[2]["id"]]},
                       headers=bob.headers).status_code == 409

    # 第二批：同一单号 -> 跳过；同金额同分钟且无单号 -> 疑似重复；同金额不同时间 -> 正常
    r2 = _upload(client, bob, book, [_img("c.png", PNG + b"C")])
    assert [i["status"] for i in r2.json()["items"]] == ["duplicate"]
    fake_ocr_items = [
        _entry("56.00", "2026-10-06T09:30:50"),   # 同分钟 -> suspect
        _entry("56.00", "2026-10-06T09:31:10"),   # 不同分钟 -> ready
    ]
    imports_mod.set_recognizer(lambda _d, _c: fake_ocr_items)
    r3 = _upload(client, bob, book, [_img("d.png")])
    assert [i["status"] for i in r3.json()["items"]] == ["suspect", "ready"]
    # 疑似重复由用户决定是否导入
    sus = r3.json()["items"][0]["id"]
    assert client.post(f"/books/{book}/imports/{r3.json()['batch_id']}:confirm",
                       json={"item_ids": [sus]}, headers=bob.headers).status_code == 200


def test_only_uploader_can_confirm_or_view(client, sessions, fake_ocr):
    api = Api(client, sessions)
    owner, bob = api.user(), api.user()
    book = api.book(owner)
    api.add_member(owner, bob, book)
    r = _upload(client, bob, book, [_img("a.png", PNG + b"A")])
    bid = r.json()["batch_id"]
    iid = r.json()["items"][0]["id"]
    assert client.get(f"/books/{book}/imports/{bid}", headers=owner.headers).status_code == 403
    assert client.post(f"/books/{book}/imports/{bid}:confirm", json={"item_ids": [iid]},
                       headers=owner.headers).status_code == 403
    outsider = api.user()
    assert _upload(client, outsider, book, [_img("a.png")]).status_code == 403
