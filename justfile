set shell := ["bash", "-cu"]

# 列出可用命令
default:
    @just --list

# 打包作业：just pack task1|task2|all
pack target="all":
    case "{{target}}" in \
      task1) bash scripts/package-task1.sh ;; \
      task2) bash scripts/package-task2.sh ;; \
      all) bash scripts/package-task1.sh && bash scripts/package-task2.sh ;; \
      *) echo "未知目标：{{target}}，可用：task1 task2 all" >&2; exit 1 ;; \
    esac


mcp: 
  npx -y @penpot/mcp@latest

web:
  cd app && npm run web

# 后端：同步依赖
server-sync:
  cd server && uv sync --group dev

# 后端：开发服务（http://127.0.0.1:8000/docs）
server-dev:
  cd server && uv run uvicorn main:app --reload

# 后端：单元与接口测试（临时库，不碰 ledger.db）
server-test:
  cd server && uv run pytest -q

# 后端：静态检查
server-lint:
  cd server && uv run pylint app --disable=C0116

# 月末储钱目标提醒，可带日期：just server-month-end --date 2026-10-31
server-month-end *args:
  cd server && uv run python -m app.jobs month-end {{args}}
