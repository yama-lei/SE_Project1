set shell := ["bash", "-cu"]

# 列出可用命令
default:
    @just --list

# 打包实验一：校验标签与基线，输出 report/task1/request.pdf 和 dist/*.zip
task1:
    bash scripts/package-task1.sh

# 打包实验二：编译报告并输出 dist/*.zip
task2:
    bash scripts/package-task2.sh

# 依次打包实验一和实验二
all: task1 task2
