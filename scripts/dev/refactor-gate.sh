#!/usr/bin/env bash
# 统一回归入口：
#   quick   编辑中快速反馈（前端静态检查 + 直接相关测试，不启隔离后端）
#   module  模块收尾（含隔离后端启动验收 + 分拆邻接测试）
#   full    准备合并（硬红线卫生检查 + 前端检查 + 隔离后端启动验收 + 全量离线测试）
#   public  准备推公开仓（完整公开树启发式复核）
#   release 准备发布（full + 原生引擎协议慢测 + 核心桌面冒烟集）
#   desktop 显式全量桌面/浏览器视觉与交互回归
set -euo pipefail
cd "$(dirname "$0")/../.."
mode="${1:-full}"
case "$mode" in
  quick)   args=(--changed) ;;
  module)  args=(--module) ;;
  full)    args=() ;;
  public)  args=() ;;
  release) args=() ;;
  desktop) args=(--desktop) ;;
  *) echo "用法: $0 {quick|module|full|public|release|desktop}" >&2; exit 2 ;;
esac

python3 -c 'import sys; sys.exit(0 if sys.version_info >= (3, 11) else 1)' || {
  echo "GATE FAIL: Python ≥3.11 必需；请先准备 Caroline 托管运行时。" >&2; exit 1;
}
if [[ "$mode" == public ]]; then
  python3 scripts/check_public_tree.py --reviewed || { echo "GATE FAIL: 公开树审核"; exit 1; }
  echo "GATE PASS ($mode)"
  exit 0
fi
if [[ "$mode" == full || "$mode" == release ]]; then
  python3 scripts/check_public_tree.py --hygiene --reviewed || { echo "GATE FAIL: 仓库卫生与敏感信息检查"; exit 1; }
fi
python3 scripts/check_frontend.py >/dev/null || { echo "GATE FAIL: 前端静态检查"; exit 1; }
if [[ "$mode" == module || "$mode" == full || "$mode" == release ]]; then
  python3 caroline/lib/provision/install_check.py --root "$PWD" || {
    echo "GATE FAIL: 隔离后端启动验收" >&2; exit 1;
  }
fi
if ((${#args[@]})); then
  python3 scripts/dev/run-tests.py "${args[@]}"
else
  python3 scripts/dev/run-tests.py
fi
if [[ "$mode" == release ]]; then
  python3 scripts/dev/run-tests.py --native
  python3 scripts/dev/run-tests.py --desktop-smoke
fi
if [[ "$mode" == full || "$mode" == release ]]; then
  # 仅在干净工作树通过 full/release 时落盘门禁回执到 .git 内，供 release --skip-gate 核对 HEAD。
  if [ -z "$(git status --porcelain 2>/dev/null)" ]; then
    _git_dir="$(git rev-parse --git-dir 2>/dev/null || true)"
    _head_rev="$(git rev-parse HEAD 2>/dev/null || true)"
    if [ -n "$_git_dir" ] && [ -n "$_head_rev" ]; then
      python3 - "$_git_dir/caroline-gate-pass.json" "$_head_rev" "$mode" <<'PYSTAMP'
import datetime, json, os, sys, tempfile
target, rev, mode = sys.argv[1:4]
data = {
    "schema": 1,
    "rev": rev,
    "mode": mode,
    "passed_at": datetime.datetime.now(datetime.timezone.utc).isoformat(),
}
fd, tmp = tempfile.mkstemp(prefix=".gate-pass-", dir=os.path.dirname(target) or ".")
try:
    with os.fdopen(fd, "w", encoding="utf-8") as stream:
        json.dump(data, stream, ensure_ascii=False, indent=2)
        stream.write("\n")
    os.replace(tmp, target)
finally:
    if os.path.exists(tmp):
        os.unlink(tmp)
PYSTAMP
    fi
  fi
fi
echo "GATE PASS ($mode)"
