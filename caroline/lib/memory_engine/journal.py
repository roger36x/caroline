"""旧流水文件 journal.md 的追加写入。格式单一源。

流水现在写在数据目录的 events/ 下(event_store)。journal.md 只在两种情况下还会被追加:
用 `caroline-events legacy-writes --on` 恢复 recap 的旧写入,或非受管的维护环境直接追加。
折叠与积压识别已随蒸馏流程下线。文件 = 头部两索引 + --- + 日段。
"""
import os
import threading
from datetime import date, datetime

from . import layout

TPL = ("# journal — {ws}\n\n"
       "> 旧流水文件。流水现在写在数据目录的 events/ 下,用 caroline-events query 查询。\n\n"
       "## 日期索引\n\n## 关键信息索引\n\n---\n\n")
_APPEND_LOCK = threading.Lock()


def path_of(root, ws):
    s0 = layout.workspace_layout(root, ws)["journal"]
    return os.path.join(s0, "journal.md")


def append(root, ws, note, key=None, dedupe=None):
    """顶插一条流水到当天日段。

    ``dedupe`` 是调用方提供的稳定幂等键；同一个键已经落盘时直接返回，不再追加。
    标记跟正文放在同一次写入里，避免另建 receipt 后出现「receipt 有了、正文没写」的裂缝。
    """
    path = path_of(root, ws)
    os.makedirs(os.path.dirname(path), exist_ok=True)
    marker = f"<!-- journal-dedupe:{dedupe} -->" if dedupe else ""
    with _APPEND_LOCK:
        try:
            with open(path, encoding="utf-8") as f:
                text = f.read()
        except FileNotFoundError:
            text = TPL.format(ws=ws)
        if marker and marker in text:
            return path
        today = date.today().isoformat()
        suffix = f" {marker}" if marker else ""
        entry = f"{datetime.now().strftime('%H:%M')} {note.strip()}{suffix}"
        day_hdr = f"## d-{today}\n"
        if day_hdr in text:
            text = text.replace(day_hdr, f"{day_hdr}{entry}\n", 1)
        else:
            text = text.replace("## 日期索引\n", f"## 日期索引\n- {today} → #d-{today}\n", 1)
            text = text.replace("\n---\n\n", f"\n---\n\n{day_hdr}{entry}\n\n", 1)
        if key:
            text = text.replace("## 关键信息索引\n",
                                f"## 关键信息索引\n- {key.strip()} → #d-{today}\n", 1)
        with open(path, "w", encoding="utf-8") as f:
            f.write(text)
    return path
