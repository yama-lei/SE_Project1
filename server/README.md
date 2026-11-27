# 共享记账后端（FastAPI + SQLite）

## 运行

```bash
cd server
uv sync --group dev
uv run uvicorn main:app --reload
# 健康检查：http://127.0.0.1:8000/health
# 交互文档：http://127.0.0.1:8000/docs
```

等价的 just 命令：`just server-sync`、`just server-dev`、`just server-test`、`just server-lint`。

## 模块与接口

| 模块（component.puml） | 文件 | 主要接口 | 需求 |
| --- | --- | --- | --- |
| 账号 | `app/routers/auth.py` | `POST /users/register`、`POST /users/login` | REQ-030 |
| 账本与成员 | `app/routers/books.py` | 建账、列表/详情、成员列表、邀请码（生成/列表）、加入（7 天有效）、退出、任免与转让所有权 | REQ-001～004、REQ-024 |
| 收支记录 | `app/routers/records.py` | 新增（可带 `X-Request-ID` 幂等）、修改、删除草稿、提交、撤回、重新提交、作废 | REQ-005/007/009/015/017/025 |
| 查询统计 | `app/routers/query.py` | 组合查询（分页）、期间统计（分类/成员） | REQ-011/012/029 |
| 预算与结算 | `app/routers/settlements.py` | 设置/查看月度预算（80%、超 100% 提醒）、发起结算（必须带 `X-Request-ID`）、结算历史 | REQ-013/014/017/023 |
| 截图导入 | `app/routers/imports.py` | 上传 1～9 张 jpg/png（base64 JSON）、查看批次、勾选确认生成草稿 | REQ-006/015/016 |
| 储钱目标 | `app/routers/goals.py` | 设置本人月度额度、记录“忍住没买”、查看进度 | REQ-027 |
| 操作记录 | `app/routers/audits.py` | 只读查询（按操作者/类型/时间筛选） | REQ-019 |
| 通知 | `app/routers/notifications.py` | 我的通知、标记已读 | REQ-020 |
| 公共服务 | `app/perm.py`、`app/deps.py`、`app/services.py` | 权限矩阵、登录态、操作记录、通知、幂等、金额/时间口径 | REQ-004/015/017/021 |

约定：

- 金额以分存取，HTTP 入参用字符串（如 `"12.34"`），不用 float。
- 发生时间、结算期间、预算月份按北京时间解释。
- 草稿只对创建者可见；已退出成员的记录保留，并在结果中标注 `creator_status: "已退出"`。
- 月末提醒需要定时运行：`just server-month-end`（非月末执行不会发出提醒，重复执行不会重复提醒）。

## 截图识别

识别服务尚未接入。`app/routers/imports.py` 提供 `set_recognizer(fn)` 注入点；未注入时每张图返回“识别服务未配置”的失败条目。

## 已知问题（待确认后修复，未改动）

- `records._transition`（提交/撤回/作废）为先读后写的版本检查，并发时可能两个请求都成功；SQLite 并发下可能报 `database is locked`（REQ-018）。对应用例为 `tests/test_records.py::test_concurrent_void_and_withdraw_only_one_wins`（xfail）。
- `POST /books/{id}/records` 的 `amount` 为 float，`1.005` 会被存成 `1.00`，不符合 REQ-015。
- 新增记录的 `occurred_at` 带时区时直接丢弃时区，未换算为北京时间。
- `books` 转让所有权时的“恰好一名所有者”检查在 `autoflush=False` 下读的是修改前的数据，检查形同虚设；数据库层没有“每账本仅一名 owner”的部分唯一索引。

## 自查

```bash
just server-test
just server-lint
```
