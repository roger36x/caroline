#!/usr/bin/env python3
"""Claude PreToolUse 钩子(Read):拦截适配器归档的回读。

两条规则,判定单一源在 memory_engine/gate.py:
- 请求快照(live-request-context-*.txt)任何读法都拒;
- 其余适配器归档只拦整份读回,带 offset/limit 的定位读放行。

engine 缺失时降级为不拦,避免辅助判定阻断正常读取。
"""
import json
import sys
from pathlib import Path

_ENGINE_LIB = str(Path(__file__).resolve().parents[4] / "caroline" / "lib")
if _ENGINE_LIB not in sys.path:
    sys.path.insert(0, _ENGINE_LIB)
try:
    from memory_engine.gate import (SNAPSHOT_MSG, ARCHIVE_MSG, gate_text,
                                    snapshot_blocked_target, archive_bulk_blocked_target)
except Exception:
    SNAPSHOT_MSG = ARCHIVE_MSG = ""

    def gate_text(template, **values):
        return template.format(**values) if values else template

    def snapshot_blocked_target(value, cwd=""):
        return False

    def archive_bulk_blocked_target(value, cwd=""):
        return None


def deny(reason):
    print(json.dumps({"hookSpecificOutput": {
        "hookEventName": "PreToolUse",
        "permissionDecision": "deny",
        "permissionDecisionReason": gate_text(reason),
    }}))


def main():
    try:
        data = json.load(sys.stdin)
    except Exception:
        sys.exit(0)
    tool_input = data.get("tool_input") or {}
    path = tool_input.get("file_path") or ""
    if isinstance(path, str) and path:
        cwd = data.get("cwd") or ""
        if snapshot_blocked_target(path, cwd):
            deny(SNAPSHOT_MSG)
            sys.exit(0)
        # 带 offset/limit 的定位读不会放大上下文，只拦截整份回读。
        if not (tool_input.get("offset") or tool_input.get("limit")):
            hit = archive_bulk_blocked_target(path, cwd)
            if hit:
                deny(gate_text(ARCHIVE_MSG, path=path, size=hit[1]))
    sys.exit(0)


if __name__ == "__main__":
    main()
