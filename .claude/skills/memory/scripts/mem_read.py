#!/usr/bin/env python3
"""记忆读入口:替调用方解析记忆实例根,读取项目模型与 _sealed 条目。

    mem_read.py show --id <id>
    mem_read.py search <词> [更多词] [--tier notes|sealed]
    mem_read.py list [--tier notes|sealed]

只读。写入走 mem_add / mem_update。图谱、冲突、来源追踪和到期复审随 curator 下线,
调用时返回退役提示;流水用 caroline-events query 查询。
"""
import sys
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))
from _mem_common import EngineError, work_root  # noqa: E402
from memory_engine import commands  # noqa: E402


def main(argv):
    if not argv or argv[0] in ("-h", "--help"):
        print(__doc__)
        return 0
    try:
        print(commands.read_text(str(work_root()), argv))
    except EngineError as e:
        print("✗ " + str(e), file=sys.stderr)
        return e.rc
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
