#!/usr/bin/env python3
"""校验 _sealed 条目:frontmatter 可解析、编号合法且唯一并与文件名一致、summary 与正文非空、
正文不含 emoji。有问题时非零退出。"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _mem_common import work_root, ensure_instance, run_engine
from memory_engine import commands


def main():
    root = work_root()
    ensure_instance(root)
    run_engine(commands.lint, str(root))


if __name__ == "__main__":
    main()
