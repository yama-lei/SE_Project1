from __future__ import annotations
ROLE_OWNER = "owner"
ROLE_ADMIN = "admin"
ROLE_MEMBER = "member"

_RANK = {ROLE_MEMBER: 1, ROLE_ADMIN: 2, ROLE_OWNER: 3}

# 操作 -> 最低角色
MIN_ROLE: dict[str, str] = {
    "invite": ROLE_ADMIN,  # REQ-002
    "void": ROLE_ADMIN,  # REQ-009（合并入 REQ-007 实现）
    "edit_any": ROLE_ADMIN,  # REQ-007：管理员可修改他人已入账记录，修改后通知对方
    "budget": ROLE_ADMIN,  # REQ-013
    "settle": ROLE_ADMIN,  # REQ-014
    "manage_role": ROLE_OWNER,  # REQ-024 任免/转让
    "record": ROLE_MEMBER,  # 记账基线
    "read": ROLE_MEMBER,
}


def has_role(user_role: str | None, required: str) -> bool:
    """比较角色等级。user_role 为 None 表示非成员/已退出。"""
    if user_role is None:
        return False
    return _RANK.get(user_role, 0) >= _RANK.get(required, 99)


def can_do(action: str, user_role: str | None) -> bool:
    """查权限矩阵。服务端每个写入口都必须调这个，不只靠前端藏按钮。"""
    required = MIN_ROLE.get(action)
    if required is None:
        return False
    return has_role(user_role, required)


# 收支状态机（对应 state.puml + REQ-025）。
# (当前状态, 动作) -> (下一状态, 允许的角色描述)
# 角色细化在路由层再判断“本人/管理员”。
TRANSITIONS: dict[tuple[str, str], str] = {
    ("draft", "submit"): "posted",
    ("posted", "withdraw"): "withdrawn",
    ("withdrawn", "resubmit"): "posted",
    ("posted", "void"): "voided",
    ("posted", "settle"): "settled",
}

TERMINAL = {"voided", "settled"}


def next_status(current: str, action: str) -> str | None:
    """返回下一状态；不允许的转换返回 None，调用方必须 409 拒绝。"""
    return TRANSITIONS.get((current, action))
