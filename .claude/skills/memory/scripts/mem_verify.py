#!/usr/bin/env python3
"""已退役。

记忆条目不再有置信度档位,也没有人工核实入口。本文件留着只为把这件事说清楚:
旧说明与历史会话里还写着 mem_verify,直接删掉只会得到一句 FileNotFoundError。
"""
import sys

MSG = __doc__.strip()

if __name__ == "__main__":
    print("✗ mem_verify 已退役。\n\n" + MSG, file=sys.stderr)
    sys.exit(2)
