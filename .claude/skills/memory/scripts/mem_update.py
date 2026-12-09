#!/usr/bin/env python3
"""更新一条 _sealed 条目的字段或正文。按 id 定位,不需指定桶。
项目模型由系统根据流水重建,不经本命令修改。"""
import argparse
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _mem_common import work_root, ensure_instance, run_engine
from memory_engine import commands


def main():
    ap = argparse.ArgumentParser(description="更新一条 _sealed 条目")
    ap.add_argument("--id", required=True)
    ap.add_argument("--summary")
    ap.add_argument("--source")
    ap.add_argument("--gaps")
    ap.add_argument("--links", help="整量覆盖 links,逗号分隔")
    ap.add_argument("--body", help="替换正文;省略则不动正文")
    ap.add_argument("--body-stdin", dest="body_stdin", action="store_true", help="正文从 stdin 读")
    ap.add_argument("--user-confirmed", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--dry-run", dest="dry_run", action="store_true")
    a = ap.parse_args()

    body = None
    if a.body is not None:
        body = a.body
    elif a.body_stdin:
        body = sys.stdin.read()
    root = work_root()
    ensure_instance(root)
    run_engine(commands.update, str(root), a.id, summary=a.summary, source=a.source,
               gaps=a.gaps, links=a.links, body=body, dry_run=a.dry_run)


if __name__ == "__main__":
    main()
