"""recap → 流水条目：逐条写入、与 journal 双写、去重、失败不拖垮 recap。"""
import json
import os
import sys
import tempfile
import queue
import threading
import unittest

sys.path.insert(0, os.path.join(os.path.dirname(__file__), "..", "lib"))

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
_argv = sys.argv
sys.argv = ["ui_server.py", os.path.join(ROOT, "frontend"), "7999", "7998", ROOT]
try:
    import engine_adapters as ea
    from engine_adapters import recap as rc
    from engine_adapters.shepherd_recap import ShepherdRecapMixin
finally:
    sys.argv = _argv

import deskcfg
import event_store
import prompt_locale


class Bus:
    def publish(self, *a, **k):
        pass


def _reply(entries, log="定了流水结果词。"):
    return "LOG:" + log + "\nEVENT:" + json.dumps(
        {"task_changes": [], "memory_candidates": [], "entries": entries}, ensure_ascii=False)


class RecapEntries(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.ad = ea.ClaudeAdapter(self.tmp.name, self.tmp.name, Bus())
        self.sid = self.ad.create_session("desk-iter")["id"]
        self.ad.index[self.sid]["engine_sid"] = "fake-uuid"
        self.ad.index[self.sid]["title"] = "测试会话"
        self._data_home = deskcfg.DATA_HOME
        deskcfg.DATA_HOME = self.tmp.name
        self._delay = rc.RECAP_DELAY_S
        rc.RECAP_DELAY_S = 0.05
        self.prompts = []

    def tearDown(self):
        self.ad._recap_cancel(self.sid)
        rc.RECAP_DELAY_S = self._delay
        deskcfg.DATA_HOME = self._data_home
        self.tmp.cleanup()

    def _rows(self):
        return [row for row in event_store.scan(self.tmp.name) if row.get("type") == "entry"]

    def _run(self, seq, reply, want=None):
        writers = queue.Queue()
        def generate(sid, run, snap):
            writers.put(threading.current_thread())
            self.prompts.append(rc.recap_prompt(snap))
            return reply
        self.ad.recap_generate = generate
        mid = f"u{seq}"
        self.ad._append_msg(self.sid, {"info": {"id": mid, "role": "user", "sessionID": self.sid,
                                                "seq": seq, "source": self.ad.SRC_USER},
                                       "parts": [{"type": "text", "text": f"第 {seq} 轮"}]})
        self.ad._turn_seq[self.sid] = seq
        before = len(self.prompts)
        self.ad._recap_arm(self.sid, {"seq": seq, "source": self.ad.SRC_USER, "opts": {}})
        # run.finished 早于用量和状态文件写入。等本轮定时线程退出后再读文件和清理临时目录。
        writer = writers.get(timeout=10)
        writer.join(timeout=10)
        self.assertFalse(writer.is_alive(), 'recap 写入线程未按时退出')
        self.assertGreater(len(self.prompts), before)
        if want is not None:
            self.assertGreaterEqual(len(self._rows()), want)

    def _journal(self):
        path = os.path.join(self.tmp.name, ".memory", "desk-iter", "journal", "journal.md")
        with open(path, encoding="utf-8") as handle:
            return handle.read()

    def test_逐条写入并与_journal_双写(self):
        self._run(2, _reply([
            {"kind": "决定", "topic": "Event Log", "text": "流水结果词定为七个"},
            {"kind": "发出", "topic": "release", "text": "向另一个会话询问改动范围"}]), want=2)
        rows = self._rows()
        self.assertEqual([(r["kind"], r["topic"]) for r in rows],
                         [("决定", "event-log"), ("发出", "release")])
        self.assertTrue(all(r["workflow"] == "desk-iter" and r["ref"] == self.sid for r in rows))
        self.assertNotEqual(rows[0]["receipt"], rows[1]["receipt"])
        journal = self._journal()
        self.assertIn("定了流水结果词。", journal)
        self.assertNotIn("entries", journal)

    def test_停写后只写流水且会话仍有最新_recap(self):
        import task_ledger
        event_store.set_legacy_writes(self.tmp.name, enabled=False)
        self.assertFalse(event_store.legacy_writes_enabled(self.tmp.name))
        self._run(2, _reply([{"kind": "决定", "topic": "event-log", "text": "停止写旧链路"}]), want=1)
        self.assertEqual(len(self._rows()), 1)
        with self.assertRaises(FileNotFoundError):
            self._journal()
        self.assertFalse(task_ledger.read(self.tmp.name).get("memory_candidates"))
        self.assertIn("recap", self.ad.index[self.sid])
        # 标记文件不被当成流水文件读取；恢复后继续双写。
        event_store.set_legacy_writes(self.tmp.name, enabled=True)
        self._run(3, _reply([{"kind": "完成", "topic": "event-log", "text": "恢复双写"}]), want=2)
        self.assertEqual(len(self._rows()), 2)
        self.assertTrue(self._journal())

    def test_下一次_recap_带上已记录条目且只接受给出过的_replaces(self):
        self._run(2, _reply([{"kind": "决定", "topic": "board", "text": "总表读全部工作流"}]), want=1)
        first = self._rows()[0]
        self._run(3, _reply([
            {"kind": "决定", "topic": "board", "text": "总表改为只取数字", "replaces": first["id"]},
            {"kind": "决定", "topic": "board", "text": "排除只读指定名单", "excluded": True,
             "replaces": "ev_0000000000000000000"}], log="改了总表范围。"), want=3)
        self.assertIn(first["id"], self.prompts[-1])
        self.assertIn('"topics":["board"]', self.prompts[-1])
        rows = self._rows()
        self.assertEqual(rows[1]["replaces"], first["id"])
        self.assertNotIn("excluded", rows[1])
        self.assertIs(rows[2]["excluded"], True)
        self.assertNotIn("replaces", rows[2])

    def test_不合规条目被丢弃且有上限(self):
        many = [{"kind": "完成", "topic": "t", "text": f"第 {i} 件"} for i in range(12)]
        self._run(2, _reply([{"kind": "纠正", "text": "不是结果词"}, {"kind": "完成", "text": " "},
                             "不是对象"] + many), want=rc.RECAP_ENTRIES_MAX - 3)
        rows = self._rows()
        self.assertEqual(len(rows), rc.RECAP_ENTRIES_MAX - 3)
        self.assertTrue(all(r["kind"] == "完成" for r in rows))

    def test_英文结果词换回中文且文本截断(self):
        self._run(2, _reply([{"kind": "Blocked", "topic": "ci", "text": "x" * 500}]), want=1)
        row = self._rows()[0]
        self.assertEqual(row["kind"], "受阻")
        self.assertLessEqual(len(row["text"]), rc.RECAP_ENTRY_CHARS)

    def test_同一回合重放不重复写(self):
        event = {"entries": [{"kind": "完成", "topic": "t", "text": "做完了"}]}
        self.assertEqual(self.ad._recap_events(self.sid, 5, event, {}), 1)
        self.assertEqual(self.ad._recap_events(self.sid, 5, event, {}), 1)
        self.assertEqual(len(self._rows()), 1)

    def test_流水写不进去时_journal_照常落盘(self):
        with open(os.path.join(self.tmp.name, "events"), "w", encoding="utf-8") as handle:
            handle.write("占住目录名")
        self._run(2, _reply([{"kind": "完成", "topic": "t", "text": "做完了"}]))
        self.assertIn("定了流水结果词。", self._journal())
        with open(self.ad._recap_state_path(), encoding="utf-8") as handle:
            self.assertEqual(json.load(handle)["last_result"], "written")

    def _memory_with_pending(self):
        from memory_engine import claims, project_memory as pm
        from memory_engine.frontmatter import write_note
        mem = os.path.join(self.tmp.name, ".memory")
        body = ("## 项目概况\n\n背景。\n\n## 待你处理\n\n### 待决定\n\n- **同步与重启**：是否现在同步。\n\n"
                "## 当前进展与风险\n\n### 事项甲\n\n进行中。\n\n## 已定方案与长期约束\n\n- 不在默认分支提交。\n")
        write_note(pm.model_path(mem, "desk-iter"), {
            "id": pm.model_id("desk-iter"), "type": "project", "tier": "notes", "kind": "judgment",
            "confidence": "reported", "role": "rollup", "status": "正常"}, body)
        assert claims.seed(mem, "desk-iter", body) == 3
        table, _ = claims.load(mem, "desk-iter", body, None, rows=[])
        return next(c["id"] for c in table.values() if c["kind"] == "todo")

    def test_指认只接受给出过的未结事项且须是有结果的记录(self):
        target = self._memory_with_pending()
        self._run(2, _reply([
            {"kind": "决定", "topic": "sync", "text": "用户同意同步", "closes": [target, "m_zzzz"]},
            {"kind": "提出", "topic": "sync", "text": "是否顺带重启", "closes": [target]},
            {"kind": "完成", "topic": "sync", "text": "格式不对的指认", "closes": target}]), want=3)
        rows = self._rows()
        self.assertEqual([row.get("closes") for row in rows], [[target], None, None])
        # 提示里给出了未结清单；长期约束不在可指认的范围内。
        prompt = self.prompts[-1]
        self.assertIn(rc.RECAP_OPEN_HEAD + '[{"id":"%s","kind":"待决定","text":"同步与重启"}]' % target, prompt)
        self.assertNotIn("不在默认分支提交", prompt)
        # 下一轮：已办结的事项不再出现在清单里；上一轮新提出、还没写进正文的问题进入清单。
        self._run(3, _reply([]))
        listed = json.loads(self.prompts[-1].split(rc.RECAP_OPEN_HEAD, 1)[1].split(rc.RECAP_TASKS_HEAD, 1)[0])
        self.assertEqual(listed, [{"id": rows[1]["id"], "kind": "提出", "text": "是否顺带重启"}])

    def test_没有未结事项时提示不带指认说明(self):
        self._run(2, _reply([{"kind": "完成", "topic": "t", "text": "做完了", "closes": ["m_abcd"]}]), want=1)
        self.assertNotIn(rc.RECAP_OPEN_HEAD, self.prompts[-1])
        self.assertNotIn(rc.RECAP_CLOSES_PROMPT, self.prompts[-1])
        self.assertNotIn("closes", self._rows()[0])

    def test_没有_entries_键时不写流水(self):
        self._run(2, 'LOG:只有日志。\nEVENT:{"task_changes":[],"memory_candidates":[]}')
        self.assertEqual(self._rows(), [])
        self.assertIn("只有日志。", self._journal())


class PromptAndRef(unittest.TestCase):
    def test_提示含七个结果词与已记录条目(self):
        prompt = rc.recap_prompt({"event_context": {"entries": [{"id": "ev_1"}], "topics": ["a"]},
                                  "task_bindings": []})
        for kind in event_store.KINDS:
            self.assertIn(kind, prompt)
        self.assertIn('{"entries":[{"id":"ev_1"}],"topics":["a"]}', prompt)
        self.assertLess(prompt.index(rc.RECAP_ENTRIES_HEAD), prompt.index(rc.RECAP_TASKS_HEAD))

    def test_英文提示的结果词都能换回(self):
        en = prompt_locale.text(rc.RECAP_ENTRIES_PROMPT, "en")
        words = en.split('"kind":"', 1)[1].split('"', 1)[0].split("|")
        self.assertEqual([event_store.normalize_kind(w) for w in words], list(event_store.KINDS))

    def test_shepherd_引用带已提交轮次(self):
        mixin = ShepherdRecapMixin()
        snap = {"_shepherd_source": {"state": {"committed_offset": 181}}}
        self.assertEqual(mixin._recap_ref("adp_x", 7, snap), "adp_x#181")
        self.assertEqual(mixin._recap_ref("adp_x", 7, {}), "adp_x")


if __name__ == "__main__":
    unittest.main()
