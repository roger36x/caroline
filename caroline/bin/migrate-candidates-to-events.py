#!/usr/bin/env python3
"""一次性把任务账本中的认知候选迁入流水（docs/event-log-plan.md 4.6）。

迁移行带 migrated: true 和原类别 legacy_kind，不写结果词。执行前备份任务账本和各工作流的
journal.md，备份目录写在输出里。重复执行不会重复写入。

用法:
    migrate-candidates-to-events.py <data_home> <memory_root>            # 预演
    migrate-candidates-to-events.py <data_home> <memory_root> --apply    # 备份后写入
"""
import json
import os
import sys

sys.path.insert(0, os.path.join(os.path.dirname(os.path.abspath(__file__)), "..", "lib"))

from event_store import migrate  # noqa: E402


def main(argv):
    args = [a for a in argv if not a.startswith("--")]
    if len(args) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 2
    data_home, mem_root = args
    if not os.path.isfile(os.path.join(data_home, "task-ledger.json")):
        print("找不到任务账本：%s" % os.path.join(data_home, "task-ledger.json"), file=sys.stderr)
        return 2
    result = migrate.run(data_home, mem_root, apply="--apply" in argv)
    print(json.dumps(result, ensure_ascii=False, indent=1))
    if not result["applied"]:
        print("以上为预演，没有写入。加 --apply 执行。", file=sys.stderr)
        return 0
    ok = (result["failed"] == 0 and result["with_kind"] == 0
          and result["migrated_by_kind"] == result["by_kind"])
    return 0 if ok else 1


if __name__ == "__main__":
    raise SystemExit(main(sys.argv[1:]))
