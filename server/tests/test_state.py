"""状态机单测。不碰 DB，纯验 perm.next_status 与报告 state.puml 一致。"""
from app.perm import TERMINAL, next_status


def test_allowed_transitions() -> None:
    assert next_status("draft", "submit") == "posted"
    assert next_status("posted", "withdraw") == "withdrawn"
    assert next_status("withdrawn", "resubmit") == "posted"
    assert next_status("posted", "void") == "voided"
    assert next_status("posted", "settle") == "settled"


def test_forbidden_transitions() -> None:
    assert next_status("draft", "void") is None
    assert next_status("draft", "settle") is None
    assert next_status("voided", "submit") is None
    assert next_status("settled", "withdraw") is None
    assert "voided" in TERMINAL and "settled" in TERMINAL
