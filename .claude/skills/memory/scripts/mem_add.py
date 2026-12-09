#!/usr/bin/env python3
"""新增一条 _sealed 条目:须留在本机的敏感信息或禁止事项,固定写入 .memory/_sealed/<id>.md。

只接受 --tier sealed(旧名 private 兼容)。pinned 与 fact 两档已随 sot 退役,传入时返回
退役提示,不写文件。校验(编号格式、正文非空、emoji、写前查重)在 memory_engine.commands。"""
import argparse
import os
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _mem_common import (TYPES, TIERS, SCOPE_ALIAS, die, domain_for_cwd, work_root,
                         ensure_instance, run_engine)
from memory_engine import commands


def main():
    ap = argparse.ArgumentParser(description="新增一条 _sealed 条目")
    ap.add_argument("--tier", choices=TIERS, help="sealed=仅限本机的敏感信息和禁止事项;其余档名已退役")
    ap.add_argument("--scope", help=argparse.SUPPRESS)   # 旧入口:shared/private/journal 等价 --tier sealed
    ap.add_argument("--ws", help=argparse.SUPPRESS)      # sealed 是用户全局的,不按工作流分;保留只为兼容旧调用
    ap.add_argument("--id", required=True, help="kebab-slug,实例内唯一")
    ap.add_argument("--type", choices=TYPES, help="user/feedback/project/reference")
    ap.add_argument("--source", help="出处(file:line/url/commit/时间戳)")
    ap.add_argument("--user-confirmed", action="store_true", help=argparse.SUPPRESS)
    ap.add_argument("--gaps", help="仍缺什么")
    ap.add_argument("--links", help="关联 id,逗号分隔")
    ap.add_argument("--summary", required=True, help="一句话")
    ap.add_argument("--body", help="正文;省略则读 stdin")
    ap.add_argument("--force", action="store_true", help="跳过写前查重(确属新条目)")
    ap.add_argument("--kind", choices=("judgment", "fact"), default="judgment", help=argparse.SUPPRESS)
    ap.add_argument("--doc-type", dest="doc_type", help=argparse.SUPPRESS)
    ap.add_argument("--keywords", help=argparse.SUPPRESS)
    ap.add_argument("--status", help=argparse.SUPPRESS)
    ap.add_argument("--dry-run", dest="dry_run", action="store_true", help="只预演,不写盘")
    a = ap.parse_args()

    tier = a.tier or (SCOPE_ALIAS.get(a.scope) if a.scope else None)
    if not tier:
        die("缺桶:--tier sealed")
    # 退役档名先于其余校验报出,且不读 stdin、不创建任何文件。
    run_engine(commands.resolve_tier, tier)
    body = a.body if a.body is not None else sys.stdin.read()
    ws = a.ws or domain_for_cwd(os.getcwd()) or "_desktop"
    root = work_root()
    ensure_instance(root)
    run_engine(commands.add, str(root), ws, tier, a.id, a.summary, body, type_=a.type,
               source=a.source, gaps=a.gaps, links=a.links, force=a.force,
               dry_run=a.dry_run, kind=a.kind)
    if not a.dry_run:
        print("  _sealed 的内容只留在本机,不进入项目模型,也不发给外部。")


if __name__ == "__main__":
    main()
