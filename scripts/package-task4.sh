#!/usr/bin/env bash
set -euo pipefail

STUDENT_ID="241220106"
STUDENT_NAME="雷业成"
FOLDER_NAME="实验4_${STUDENT_ID}_${STUDENT_NAME}"

ROOT_DIR="$(cd "$(dirname "${BASH_SOURCE[0]}")/.." && pwd)"
cd "$ROOT_DIR"
DIST_DIR="$ROOT_DIR/dist"
STAGING_DIR="$DIST_DIR/$FOLDER_NAME"
ZIP_FILE="$DIST_DIR/${FOLDER_NAME}.zip"

echo "=== 1. 编译实验报告 ==="
typst compile --root "$ROOT_DIR" report/task4/main.typ report/task4/main.pdf

echo "=== 2. 准备目录 ==="
rm -rf "$STAGING_DIR" "$ZIP_FILE"
mkdir -p "$STAGING_DIR"/{project,analyze,test}
cp report/task4/main.pdf "$STAGING_DIR/实验报告.pdf"

# project：后端源码 + CI 配置（不带虚拟环境、数据库和缓存）
rsync -a --exclude '.venv' --exclude '__pycache__' --exclude '*.db' --exclude '.coverage' \
  --exclude '.pytest_cache' --exclude '.hypothesis' server/ "$STAGING_DIR/project/server/"
mkdir -p "$STAGING_DIR/project/.github/workflows"
cp .github/workflows/ci.yml "$STAGING_DIR/project/.github/workflows/"

# analyze：三个工具的 true/false_positive.json、植入缺陷补丁和原始输出
cp -r report/task4/analyze/. "$STAGING_DIR/analyze/"

# test：测试脚本、模糊测试和崩溃样例、各次运行日志
mkdir -p "$STAGING_DIR/test/scripts"
cp server/tests/test_unit_money_time.py server/tests/test_integration_flow.py \
   server/tests/test_regressions.py "$STAGING_DIR/test/scripts/"
rsync -a --exclude '__pycache__' server/fuzz/ "$STAGING_DIR/test/fuzz/"
cp report/task4/test/*.txt "$STAGING_DIR/test/"
[ -d report/task4/img ] && cp -r report/task4/img "$STAGING_DIR/test/截图"

echo "=== 3. 压缩 ==="
cd "$DIST_DIR" && zip -r -q "${FOLDER_NAME}.zip" "$FOLDER_NAME" && rm -rf "$STAGING_DIR"
echo "产物：$ZIP_FILE"
ls -lh "$ZIP_FILE"
