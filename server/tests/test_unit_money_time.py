"""单元测试：金额与时间口径（app/services.py）。

被测函数都是纯函数，不需要数据库。用例按等价类 + 边界值设计，
每个参数化用例旁边写了它覆盖的是哪一类。
"""
from __future__ import annotations

import datetime

import pytest
from fastapi import HTTPException

from app.services import (
    MAX_CENTS,
    amount_to_cents,
    cents_text,
    clean_rid,
    month_bounds,
    now_beijing,
    to_beijing,
)


# ---------- amount_to_cents ----------


@pytest.mark.parametrize(
    ("raw", "cents"),
    [
        ("1", 100),  # 整数
        ("0.01", 1),  # 最小合法金额（下边界）
        ("12.3", 1230),  # 一位小数，补 0
        ("12.34", 1234),  # 两位小数
        ("  56.65  ", 5665),  # 前后空格会被去掉
        ("1000000", MAX_CENTS),  # 上边界，恰好等于
        ("1000000.00", MAX_CENTS),  # 上边界，带小数
        ("007.50", 750),  # 前导 0
    ],
)
def test_amount_valid(raw, cents):
    assert amount_to_cents(raw) == cents


@pytest.mark.parametrize(
    "raw",
    [
        "1.005",  # 三位小数
        "1000000.01",  # 上边界 + 1 分
        "0",  # 0 元默认不允许
        "0.00",
        "-1",  # 负数
        "1e3",  # 科学计数法
        "１２",  # 全角数字
        "12.",  # 小数点后没数字
        ".5",  # 小数点前没数字
        "",  # 空串
        "   ",  # 只有空格
        "12,34",  # 逗号小数点
        "9" * 5000,  # 超长数字串，int() 会超过 4300 位上限
    ],
)
def test_amount_invalid_is_422(raw):
    with pytest.raises(HTTPException) as exc:
        amount_to_cents(raw)
    assert exc.value.status_code == 422


def test_amount_none_is_422():
    with pytest.raises(HTTPException) as exc:
        amount_to_cents(None)
    assert exc.value.status_code == 422


def test_amount_zero_allowed_when_asked():
    # 查询的金额下限允许 0
    assert amount_to_cents("0", allow_zero=True) == 0
    assert amount_to_cents("0.00", allow_zero=True) == 0


# ---------- cents_text ----------


@pytest.mark.parametrize(
    ("cents", "text"),
    [(0, "0.00"), (5, "0.05"), (100, "1.00"), (5665, "56.65"), (-5, "-0.05"), (-1234, "-12.34")],
)
def test_cents_text(cents, text):
    assert cents_text(cents) == text


def test_cents_text_round_trip():
    for raw in ("0.01", "0.10", "9.99", "123.45", "1000000.00"):
        assert cents_text(amount_to_cents(raw)) == raw


# ---------- month_bounds ----------


def test_month_bounds_normal():
    assert month_bounds("2026-10") == (
        datetime.datetime(2026, 10, 1),
        datetime.datetime(2026, 11, 1),
    )


def test_month_bounds_december_crosses_year():
    # 12 月的下月初在下一年，最容易写错的地方
    assert month_bounds("2026-12") == (
        datetime.datetime(2026, 12, 1),
        datetime.datetime(2027, 1, 1),
    )


def test_month_bounds_january():
    assert month_bounds("2027-01")[0] == datetime.datetime(2027, 1, 1)


@pytest.mark.parametrize("month", ["2026-13", "2026-00", "2026-1", "26-10", "2026/10", "", None])
def test_month_bounds_invalid(month):
    with pytest.raises(HTTPException) as exc:
        month_bounds(month)
    assert exc.value.status_code == 422


# ---------- to_beijing ----------


def test_to_beijing_naive_unchanged():
    t = datetime.datetime(2026, 10, 5, 23, 30)
    assert to_beijing(t) == t


def test_to_beijing_from_utc_crosses_day():
    t = datetime.datetime(2026, 10, 5, 23, 30, tzinfo=datetime.timezone.utc)
    assert to_beijing(t) == datetime.datetime(2026, 10, 6, 7, 30)


def test_to_beijing_result_is_naive():
    t = datetime.datetime(2026, 10, 5, tzinfo=datetime.timezone(datetime.timedelta(hours=-5)))
    assert to_beijing(t).tzinfo is None


# ---------- clean_rid ----------


@pytest.mark.parametrize(
    ("raw", "out"),
    [(None, ""), ("", ""), ("  abc  ", "abc"), ("x" * 200, "x" * 128)],
)
def test_clean_rid(raw, out):
    assert clean_rid(raw) == out


def test_to_beijing_overflow_is_422():
    # 模糊测试找到的：最小日期带正时区，换算后会掉到公元 0 年
    t = datetime.datetime(1, 1, 1, tzinfo=datetime.timezone(datetime.timedelta(minutes=1)))
    with pytest.raises(HTTPException) as exc:
        to_beijing(t)
    assert exc.value.status_code == 422


@pytest.mark.parametrize("month", ["0000-01", "9999-12"])
def test_month_bounds_out_of_datetime_range(month):
    # 0000 年不存在；9999-12 的下月初是 10000 年
    with pytest.raises(HTTPException) as exc:
        month_bounds(month)
    assert exc.value.status_code == 422


def test_now_beijing_is_naive_and_close_to_utc_plus_8():
    now = now_beijing()
    assert now.tzinfo is None
    utc = datetime.datetime.now(datetime.timezone.utc).replace(tzinfo=None)
    assert abs((now - utc) - datetime.timedelta(hours=8)) < datetime.timedelta(seconds=5)
