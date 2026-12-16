"""用 Hypothesis 对后端接口做模糊测试。

运行：just server-fuzz（默认每个目标 2000 个样例，FUZZ_EXAMPLES 可调）
"""
from __future__ import annotations

import datetime
import os

from fastapi import HTTPException
from hypothesis import HealthCheck, given, settings
from hypothesis import strategies as st

from app.services import amount_to_cents, to_beijing
from harness import make_client, record_crash

N = int(os.environ.get("FUZZ_EXAMPLES", "2000"))
SETTINGS = settings(
    max_examples=N,
    deadline=None,
    suppress_health_check=[HealthCheck.too_slow, HealthCheck.data_too_large],
    database=None,
)
CLIENT, HEADERS, BOOK = make_client()

# 金额：既有乱七八糟的字符串，也有“看起来像数字”的字符串
amount_text = st.one_of(
    st.text(max_size=20),
    st.from_regex(r"[0-9]{1,12}(\.[0-9]{1,3})?", fullmatch=True),
    # Hypothesis 默认偏爱短串，单独加一路“长度在 1~6000 之间变化”的纯数字串
    st.integers(min_value=1, max_value=6000).map(lambda n: "1" * n),
    st.decimals(allow_nan=False, allow_infinity=False, places=3).map(str),
)
# 时间：覆盖整个 datetime 取值范围，随机带上 -12h ~ +14h 的时区
offsets = st.integers(min_value=-12 * 60, max_value=14 * 60).map(
    lambda m: datetime.timezone(datetime.timedelta(minutes=m))
)
_tz = st.one_of(st.none(), offsets)
any_time = st.one_of(
    st.datetimes(timezones=_tz),
    # 贴着 datetime 取值范围两端再加时区，专门找换算溢出
    st.datetimes(max_value=datetime.datetime(1, 1, 2), timezones=_tz),
    st.datetimes(min_value=datetime.datetime(9999, 12, 30), timezones=_tz),
)


def _call(target, method, url, **kw):
    try:
        return CLIENT.request(method, url, headers=HEADERS, **kw)
    except Exception as exc:  # pylint: disable=broad-exception-caught
        record_crash(target, {"method": method, "url": url, **kw}, exc)
        raise


@SETTINGS
@given(amount_text)
def test_amount_parser_only_raises_422(raw):
    """性质：金额解析要么返回分，要么 422，不允许别的异常。"""
    try:
        cents = amount_to_cents(raw)
    except HTTPException as exc:
        assert exc.status_code == 422
        return
    except Exception as exc:  # pylint: disable=broad-exception-caught
        record_crash("amount_to_cents", {"raw": raw}, exc)
        raise
    assert 0 < cents <= 100_000_000


@SETTINGS
@given(
    min_amount=st.one_of(st.none(), amount_text),
    max_amount=st.one_of(st.none(), amount_text),
    start=st.one_of(st.none(), any_time),
    category=st.one_of(st.none(), st.text(max_size=30)),
)
def test_query_never_500(min_amount, max_amount, start, category):
    params = {"min_amount": min_amount, "max_amount": max_amount, "category": category}
    if start is not None:
        params["start"] = start.isoformat()
    params = {k: v for k, v in params.items() if v is not None}
    r = _call("query", "GET", f"/books/{BOOK}/records", params=params)
    assert r.status_code < 500


@SETTINGS
@given(month=st.from_regex(r"[0-9]{4}-(0[1-9]|1[0-2])", fullmatch=True), amount=amount_text)
def test_budget_never_500(month, amount):
    r = _call("budget", "POST", f"/books/{BOOK}/budgets", json={"month": month, "amount": amount})
    assert r.status_code < 500


@SETTINGS
@given(amount=st.one_of(amount_text, st.floats(allow_nan=False, allow_infinity=False), st.integers()), when=any_time)
def test_create_record_never_500_and_time_is_beijing(amount, when):
    body = {"amount": amount, "direction": "expense", "occurred_at": when.isoformat()}
    r = _call("create_record", "POST", f"/books/{BOOK}/records", json=body)
    assert r.status_code < 500
    if r.status_code != 200:
        return
    # 性质：存下来的发生时间必须是换算后的北京时间
    rec_id = r.json()["id"]
    items = CLIENT.get(f"/books/{BOOK}/records", params={"limit": 200}, headers=HEADERS).json()
    stored = next(i["occurred_at"] for i in items["items"] if i["id"] == rec_id)
    CLIENT.delete(f"/records/{rec_id}", params={"version": 0}, headers=HEADERS)
    expected = to_beijing(when).isoformat()
    if stored != expected:
        err = AssertionError(f"发生时间存成了 {stored}，应为 {expected}")
        record_crash(
            "create_record_time",
            {"method": "POST", "url": f"/books/{BOOK}/records", "json": body},
            err,
        )
        raise err
