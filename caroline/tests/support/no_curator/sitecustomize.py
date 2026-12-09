"""把这个目录放进 PYTHONPATH 后，本进程及其子进程都无法导入 curator。

用于规划第三阶段验收第 1 条：禁止导入 curator 时，记忆的读写链路仍能工作。
由 test_no_curator.py 以子进程方式使用，平时不生效。
"""
import importlib.abc
import sys


class _BlockCurator(importlib.abc.MetaPathFinder):
    def find_spec(self, fullname, path=None, target=None):
        if fullname == "curator" or fullname.startswith("curator."):
            raise ImportError("curator 已被测试禁止导入: " + fullname)
        return None


sys.meta_path.insert(0, _BlockCurator())
