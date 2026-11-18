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