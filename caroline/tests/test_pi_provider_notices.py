"""本机 Provider 扩展控制通知（排队、重试、等待、错误、兼容性）的适配器契约。

通知前缀与 Provider 无关：CAROLINE_PROVIDER_QUEUE/RETRY/WAIT/ERROR/COMPAT。
"""
import json
import os
import sys
import unittest
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))
from test_pi_engine import PiCase, Proc  # noqa: E402


class ProviderNotices(PiCase):
    def _provider_error(self, ctx, code, message=None):
        message = message or f"Provider {code}"
        payload = json.dumps({"code": code, "message": message, "provider": "example-provider"},
                             ensure_ascii=False)
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "notifyType": "error",
                              "message": self.ad.PROVIDER_ERROR_PREFIX + payload}, ctx)
        return message

    def test_permission_expiry_and_provider_timeout_remain_separate_facts(self):
        sid = self.ad.create_session()["id"]
        ctx = self.ctx(sid)
        ctx["proc"] = Proc()
        frame = {"type": "extension_ui_request", "id": "expire", "method": "confirm",
                 "title": self.ad.GATE_PREFIX + "bash", "message": "{}", "timeout": 30000}
        with mock.patch("engine_adapters.pi.threading.Timer") as timer:
            self.ad.handle_event(frame, ctx)
        timer.call_args.args[1]()
        self._provider_error(ctx, "TIMEOUT", "Provider 请求超时")
        self.ad.handle_event({"type": "message_end", "message": {
            "role": "assistant", "stopReason": "error", "errorMessage": "Provider 请求超时"}}, ctx)
        self.assertEqual(ctx["_pi_permission_resolution"], "timeout")
        self.assertNotIn("engine_error", ctx)
        self.ad.handle_event({"type": "agent_settled"}, ctx)
        self.assertEqual(ctx["engine_error"], "Provider 请求超时")
        self.assertEqual(ctx["engine_failure"], {
            "source": "provider", "provider": "example-provider", "code": "TIMEOUT",
            "message": "Provider 请求超时"})
        resolved = [e for e in self.bus.events if e["type"] == "permission.resolved"][-1]
        self.assertEqual(resolved["properties"]["resolution"], "timeout")
        self.ad._finish_turn(sid, ctx, None)
        saved = self.ad.messages(sid)[-1]["info"]
        self.assertEqual(saved["error"]["code"], "TIMEOUT")
        surfaced = [e for e in self.bus.events if e["type"] == "session.error"][-1]
        self.assertEqual(surfaced["properties"]["error"]["source"], "provider")

    def test_only_provider_aborted_attributes_turn_to_expired_approval(self):
        ctx = self.ctx()
        ctx["proc"] = Proc()
        frame = {"type": "extension_ui_request", "id": "expire-abort", "method": "confirm",
                 "title": self.ad.GATE_PREFIX + "bash", "message": "{}", "timeout": 30000}
        with mock.patch("engine_adapters.pi.threading.Timer") as timer:
            self.ad.handle_event(frame, ctx)
        timer.call_args.args[1]()
        self._provider_error(ctx, "ABORTED", "Provider 请求已取消")
        self.ad.handle_event({"type": "message_end", "message": {
            "role": "assistant", "stopReason": "aborted",
            "errorMessage": "Provider 请求已取消"}}, ctx)
        self.assertEqual(ctx["engine_error"], "审批已过期，操作未执行")
        self.assertEqual(ctx["engine_failure"]["code"], "APPROVAL_TIMEOUT")
        self.assertEqual(ctx["engine_failure"]["source"], "permission")
        self.assertFalse(any(e["type"] == "session.environment"
                             and e["properties"].get("error", {}).get("code") == "APPROVAL_TIMEOUT"
                             for e in self.bus.events))

    def test_denied_approval_is_distinct_from_expiry(self):
        ctx = self.ctx()
        ctx["proc"] = Proc()
        frame = {"type": "extension_ui_request", "id": "deny", "method": "confirm",
                 "title": self.ad.GATE_PREFIX + "bash", "message": "{}"}
        with mock.patch("engine_adapters.pi.threading.Timer"):
            self.ad.handle_event(frame, ctx)
        self.assertTrue(self.ad.respond_permission("deny", False))
        self._provider_error(ctx, "ABORTED", "Provider 请求已取消")
        self.assertEqual(ctx["engine_error"], "审批已拒绝，操作未执行")
        self.assertEqual(ctx["engine_failure"]["code"], "APPROVAL_DENIED")

    def test_provider_native_codes_do_not_depend_on_message_words(self):
        for code in ("AUTH", "FORBIDDEN", "NETWORK", "TIMEOUT", "ABORTED"):
            with self.subTest(code=code):
                ctx = self.ctx()
                message = self._provider_error(ctx, code, "相同展示文案")
                self.assertNotIn("engine_error", ctx)
                self.ad.handle_event({"type": "agent_settled"}, ctx)
                self.assertEqual(ctx["engine_error"], message)
                self.assertEqual(ctx["engine_failure"], {
                    "source": "provider", "provider": "example-provider", "code": code,
                    "message": message})
                env = [e for e in self.bus.events if e["type"] == "session.environment"][-1]
                self.assertEqual(env["properties"]["error"]["code"], code)

    def test_structured_provider_error_recovers_after_successful_model_response(self):
        ctx = self.ctx()
        self._provider_error(ctx, "NETWORK", "Provider 网络连接失败")
        self.assertEqual(ctx["_request_failure"]["code"], "NETWORK")
        self.ad.handle_event({"type": "message_end", "message": {
            "role": "assistant", "stopReason": "stop", "content": []}}, ctx)
        self.assertNotIn("engine_error", ctx)
        self.assertNotIn("engine_failure", ctx)
        self.assertNotIn("_pi_provider_failure", ctx)
        self.assertNotIn("_request_failure", ctx)
        self.assertFalse([e for e in self.bus.events if e["type"] == "session.environment"])

    def test_queue_notification_is_transient_state_not_message_content(self):
        ctx = self.ctx()
        prefix = self.ad.PROVIDER_QUEUE_PREFIX
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "message": prefix + '{"phase":"queue_begin","position":3}'}, ctx)
        self.assertEqual(ctx["_provider_queue"]["position"], 3)
        queued = [e for e in self.bus.events if e["type"] == "session.queue"][-1]
        self.assertTrue(queued["properties"]["waiting"])
        self.assertEqual(ctx["order"], [])
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "message": prefix + '{"phase":"queue_end"}'}, ctx)
        self.assertNotIn("_provider_queue", ctx)
        self.assertFalse(self.bus.events[-1]["properties"]["waiting"])

    def test_retry_after_notification_is_persisted_and_cleared_by_model_output(self):
        ctx = self.ctx()
        payload = json.dumps({"attempt":2, "status":429, "delay_ms":120000,
                              "remaining_ms":90000}, ensure_ascii=False)
        with mock.patch.object(self.ad, "_checkpoint_live") as checkpoint:
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_RETRY_PREFIX + payload}, ctx)
        self.assertEqual(ctx["retry"]["attempt"], 2)
        self.assertEqual(ctx["retry"]["status"], 429)
        retry = [e for e in self.bus.events if e["type"] == "session.retry"][-1]
        # Shared projection computes remaining time at publish, after checkpointing.
        self.assertLessEqual(retry["properties"]["remaining_ms"], 90000)
        self.assertGreater(retry["properties"]["remaining_ms"], 85000)
        checkpoint.assert_called_once_with(ctx, force=True)
        with mock.patch.object(self.ad, "_checkpoint_live") as checkpoint:
            self.ad._pi_stream(ctx, {"type":"text_start", "contentIndex":0})
        self.assertIn("retry", ctx)
        checkpoint.assert_not_called()
        with mock.patch.object(self.ad, "_checkpoint_live") as checkpoint:
            self.ad._pi_stream(ctx, {"type":"text_delta", "contentIndex":0,
                                     "delta":"answer"})
        self.assertNotIn("retry", ctx)
        self.assertIn(mock.call(ctx, force=True), checkpoint.call_args_list)

    def test_sse_wait_is_diagnostic_immediately_but_visible_only_after_a_minute(self):
        ctx = self.ctx()
        ctx["_progress_at"] = __import__("time").time()
        payload = json.dumps({"kind":"waiting", "elapsed_ms":30000,
                              "remaining_ms":3570000}, ensure_ascii=False)
        with mock.patch.object(self.ad, "_checkpoint_live") as checkpoint:
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + payload}, ctx)
        self.assertEqual(ctx["_provider_wait"]["elapsed_ms"], 30000)
        self.assertNotIn("retry", ctx)
        self.assertNotIn("engine_failure", ctx)
        activity = [e for e in self.bus.events if e["type"] == "session.stalled"][-1]
        self.assertEqual(activity["properties"]["activity"]["kind"], "working")
        self.assertEqual(self.ad.turn_activity(ctx["sid"], ctx)["kind"], "working")
        checkpoint.assert_called_once_with(ctx, force=True)

        payload = json.dumps({"kind":"waiting", "elapsed_ms":60000,
                              "remaining_ms":3540000}, ensure_ascii=False)
        self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
            "message":self.ad.PROVIDER_WAIT_PREFIX + payload}, ctx)
        self.assertEqual(self.ad.turn_activity(ctx["sid"], ctx)["kind"], "provider_wait")

    def test_wait_heartbeats_do_not_postpone_soft_stall(self):
        ctx = self.ctx()
        ctx["_progress_at"] = 100.0
        for elapsed in (30000, 60000, 900000):
            # The generic reader records transport activity before dispatching
            # every notice. Provider heartbeats must not become semantic progress.
            ctx["_line_at"] = 999.0
            payload = json.dumps({"kind":"waiting", "elapsed_ms":elapsed,
                                  "remaining_ms":3600000-elapsed})
            with mock.patch.object(self.ad, "_checkpoint_live"):
                self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                    "message":self.ad.PROVIDER_WAIT_PREFIX + payload}, ctx)
        self.assertEqual(ctx["_progress_at"], 100.0)
        with mock.patch("engine_adapters.cli_store.time.time", return_value=1000.0):
            activity = self.ad.turn_activity(ctx["sid"], ctx)
        self.assertEqual(activity["kind"], "no_progress")
        self.assertEqual(activity["seconds"], 900)

    def test_wait_fence_rejects_late_request_and_notice(self):
        ctx = self.ctx(); epoch = "12345678-1234-4123-8123-123456789abc"
        def notice(kind, request_seq, notice_seq, elapsed=60000):
            payload = {"kind":kind, "request_epoch":epoch, "request_seq":request_seq,
                       "notice_seq":notice_seq}
            if kind == "waiting":
                payload.update(elapsed_ms=elapsed, remaining_ms=3600000-elapsed)
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(payload)}, ctx)
        with mock.patch.object(self.ad, "_checkpoint_live"):
            notice("request_start", 1, 1)
            notice("waiting", 1, 2)
            notice("request_start", 2, 1)
            notice("waiting", 2, 2, 70000)
            notice("waiting", 1, 3, 80000)
            notice("waiting", 2, 2, 90000)
        self.assertEqual(ctx["_provider_wait"]["elapsed_ms"], 70000)
        self.assertEqual(ctx["_provider_wait"]["request_seq"], 2)
        with mock.patch.object(self.ad, "_checkpoint_live"):
            notice("progress", 1, 4)
        self.assertIn("_provider_wait", ctx)
        with mock.patch("engine_adapters.pi.time.time", return_value=321.0), \
                mock.patch.object(self.ad, "_checkpoint_live"):
            notice("progress", 2, 3)
        self.assertNotIn("_provider_wait", ctx)
        self.assertEqual(ctx["_progress_at"], 321.0)

        other_epoch = "87654321-4321-4321-8321-cba987654321"
        payload = {"kind":"waiting", "request_epoch":other_epoch,
                   "request_seq":99, "notice_seq":99,
                   "elapsed_ms":900000, "remaining_ms":2700000}
        with mock.patch.object(self.ad, "_checkpoint_live"):
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(payload)}, ctx)
        self.assertNotIn("_provider_wait", ctx)
        self.assertEqual(ctx["_provider_wait_fence"]["epoch"], epoch)

    def test_process_fence_rejects_previous_request_in_next_turn(self):
        epoch = "12345678-1234-4123-8123-123456789abc"
        proc = mock.Mock(pid=4321)
        first = self.ctx(); first["proc"] = proc
        second = self.ctx(); second["proc"] = proc
        def send(ctx, kind, request_seq, notice_seq, elapsed=60000):
            payload = {"kind":kind, "request_epoch":epoch, "request_seq":request_seq,
                       "notice_seq":notice_seq}
            if kind == "waiting":
                payload.update(elapsed_ms=elapsed, remaining_ms=3600000-elapsed)
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(payload)}, ctx)
        first["_progress_at"] = 123.0
        first["_runner_stall"] = {"since":100.0, "active_tools":0}
        stalled_before = len([event for event in self.bus.events
                              if event["type"] == "session.stalled"])
        with mock.patch("engine_adapters.pi.time.time", return_value=1000.0), \
                mock.patch.object(self.ad, "_checkpoint_live"):
            send(first, "request_start", 1, 1)
            self.assertEqual(first["_progress_at"], 123.0)
            self.assertEqual(first["_runner_stall"]["since"], 100.0)
            self.assertNotIn("_stall_reset_at", first)
            send(first, "waiting", 1, 2)
            send(second, "request_start", 1, 1)
            send(second, "waiting", 1, 3)
        projected = [event["properties"]["activity"] for event in self.bus.events[stalled_before:]
                     if event["type"] == "session.stalled"]
        self.assertEqual(len(projected), 2)
        self.assertTrue(all(activity["kind"] == "no_progress" for activity in projected))
        self.assertNotIn("_provider_wait", second)
        self.assertNotIn("_provider_wait_fence", second)
        with mock.patch("engine_adapters.cli_store.time.time", return_value=1000.0):
            self.assertEqual(self.ad.turn_activity(second["sid"], first)["kind"], "no_progress")
        with mock.patch.object(self.ad, "_checkpoint_live"):
            send(second, "request_start", 2, 1)
            send(second, "waiting", 2, 2, 70000)
        self.assertEqual(second["_provider_wait"]["request_seq"], 2)
        self.assertEqual(second["_provider_wait"]["elapsed_ms"], 70000)

    def test_new_request_progress_clears_previous_request_wait(self):
        ctx = self.ctx(); epoch = "12345678-1234-4123-8123-123456789abc"
        start_one = {"kind":"request_start", "request_epoch":epoch,
                     "request_seq":1, "notice_seq":1}
        waiting = {"kind":"waiting", "request_epoch":epoch, "request_seq":1,
                   "notice_seq":2, "elapsed_ms":60000, "remaining_ms":3540000}
        start_two = {"kind":"request_start", "request_epoch":epoch,
                     "request_seq":2, "notice_seq":1}
        progress = {"kind":"progress", "request_epoch":epoch,
                    "request_seq":2, "notice_seq":2}
        ctx["_progress_at"] = 123.0
        with mock.patch.object(self.ad, "_checkpoint_live"):
            for payload in (start_one, waiting, start_two, progress):
                self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                    "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(payload)}, ctx)
        self.assertNotIn("_provider_wait", ctx)
        self.assertEqual(ctx["_provider_wait_fence"]["request_seq"], 2)
        self.assertGreater(ctx["_progress_at"], 123.0)
        # Request starts may publish the unchanged current activity to clear a
        # stale wait, but only explicit progress reports semantic recovery.
        projected = [event["properties"]["activity"]["kind"] for event in self.bus.events
                     if event["type"] == "session.stalled"]
        self.assertEqual(projected.count("working"), 1)
        self.assertGreaterEqual(projected.count("no_progress"), 2)

    def test_invalid_high_notice_does_not_advance_fence(self):
        ctx = self.ctx(); epoch = "12345678-1234-4123-8123-123456789abc"
        def send(notice_seq, elapsed, remaining):
            payload = {"kind":"waiting", "request_epoch":epoch, "request_seq":1,
                       "notice_seq":notice_seq, "elapsed_ms":elapsed,
                       "remaining_ms":remaining}
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(payload)}, ctx)
        start = {"kind":"request_start", "request_epoch":epoch,
                 "request_seq":1, "notice_seq":1}
        with mock.patch.object(self.ad, "_checkpoint_live"):
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_WAIT_PREFIX + json.dumps(start)}, ctx)
            send(2, 60000, 3540000)
            send(100, 61000, "invalid")
            send(3, 62000, 3538000)
        self.assertEqual(ctx["_provider_wait"]["elapsed_ms"], 62000)
        self.assertEqual(ctx["_provider_wait_fence"]["notice_seq"], 3)

    def test_request_observer_during_backoff_preserves_native_retry(self):
        ctx = self.ctx()
        with mock.patch.object(self.ad, '_checkpoint_live'):
            self.ad.handle_event({'type':'extension_ui_request', 'method':'notify',
                'message':self.ad.PROVIDER_RETRY_PREFIX + json.dumps({'attempt':1, 'status':429,
                    'delay_ms':90000, 'remaining_ms':90000})}, ctx)
            before = len(self.bus.events)
            self.ad.handle_event({'type':'extension_ui_request', 'method':'notify',
                'message':self.ad.PROVIDER_WAIT_PREFIX + json.dumps({'kind':'waiting', 'phase':'retry',
                    'elapsed_ms':30000, 'remaining_ms':3570000})}, ctx)
        self.assertEqual(ctx['retry']['status'], 429)
        self.assertNotIn('_provider_wait', ctx)
        self.assertEqual(len(self.bus.events), before)

    def test_malformed_or_untrusted_retry_notifications_are_ignored(self):
        ctx = self.ctx(); before = len(self.bus.events)
        for value in ["not-json", '{"attempt":1,"status":401,"remaining_ms":9}',
                      '{"attempt":"bad","status":429,"remaining_ms":9}']:
            self.ad.handle_event({"type":"extension_ui_request", "method":"notify",
                "message":self.ad.PROVIDER_RETRY_PREFIX + value}, ctx)
        self.assertNotIn("retry", ctx)
        self.assertEqual(len(self.bus.events), before)

    def test_compaction_provider_progress_clears_wait_without_assistant_content(self):
        ctx = self.ctx()
        ctx['_provider_wait'] = {'elapsed_ms':30000, 'remaining_ms':3570000}
        with mock.patch.object(self.ad, '_checkpoint_live'):
            self.ad.handle_event({'type':'extension_ui_request','method':'notify',
                'message':self.ad.PROVIDER_WAIT_PREFIX + '{"kind":"progress"}'}, ctx)
        self.assertNotIn('_provider_wait', ctx)
        self.assertFalse(ctx['parts'])
        self.assertEqual(self.bus.events[-1]['type'], 'session.stalled')
        self.assertEqual(self.bus.events[-1]['properties']['seconds'], 0)

    def test_compatibility_degradation_is_visible_and_does_not_fail_turn(self):
        ctx = self.ctx()
        payload = json.dumps({"compatibilityVersion": 1, "direction": "output",
                              "action": "ignored_output_metadata", "kind": "output",
                              "fields": ["request_id"]})
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "notifyType": "warning",
                              "message": self.ad.PROVIDER_COMPAT_PREFIX + payload}, ctx)
        self.assertNotIn("engine_error", ctx)
        self.assertEqual(ctx["_pi_compatibility"][-1]["fields"], ["request_id"])
        warning = [e for e in self.bus.events if e["type"] == "session.environment"][-1]
        self.assertEqual(warning["properties"]["stage"], "provider_compatibility")
        self.assertEqual(warning["properties"]["state"], "warning")
        self.assertEqual(warning["properties"]["label"], "部分运行信息暂不可用")
        self.assertEqual(warning["properties"]["details"],
                         ["不影响正常对话；排队状态等辅助信息可能无法显示。"])
        self.assertNotIn("ignored_output_metadata", json.dumps(warning, ensure_ascii=False))
        self.assertNotIn("request_id", json.dumps(warning, ensure_ascii=False))

    def test_malformed_compatibility_notification_is_not_trusted(self):
        ctx = self.ctx()
        payload = json.dumps({"compatibilityVersion": 1, "direction": "output",
                              "action": "ignored", "kind": "output",
                              "fields": [{"secret": True}]})
        before = len(self.bus.events)
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "message": self.ad.PROVIDER_COMPAT_PREFIX + payload}, ctx)
        self.assertEqual(len(self.bus.events), before)
        self.assertNotIn("_pi_compatibility", ctx)

    def test_structured_compaction_error_is_isolated_from_turn_failure(self):
        ctx = self.ctx()
        self.ad.handle_event({"type": "compaction_start", "reason": "threshold"}, ctx)
        payload = json.dumps({"code": "NETWORK", "message": "Provider 网络连接失败"},
                             ensure_ascii=False)
        self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                              "notifyType": "error",
                              "message": self.ad.PROVIDER_ERROR_PREFIX + payload}, ctx)
        self.assertNotIn("engine_error", ctx)
        self.assertNotIn("engine_failure", ctx)
        self.assertEqual(ctx["_pi_compaction_failure"]["code"], "NETWORK")
        warning = [e for e in self.bus.events if e["type"] == "session.environment"][-1]
        self.assertEqual(warning["properties"]["stage"], "compaction")
        self.assertEqual(warning["properties"]["error"]["source"], "provider")
        self.ad.handle_event({"type": "compaction_end", "reason": "threshold",
                              "status": "failed", "errorMessage": "Provider 网络连接失败"}, ctx)
        compact = [e for e in self.bus.events if e["type"] == "session.compact"][-1]
        self.assertEqual(compact["properties"]["failure"]["code"], "NETWORK")
        self.assertNotIn("engine_failure", ctx)

    def test_origin_falls_back_to_turn_provider_when_payload_omits_or_forges_it(self):
        for claimed, expected in ((None, "turn-provider"), ("bad name!", "turn-provider"),
                                  ("local.one", "local.one")):
            with self.subTest(claimed=claimed):
                ctx = self.ctx()
                ctx["_notice_provider"] = "turn-provider"
                payload = {"code": "NETWORK", "message": "网络连接失败"}
                if claimed is not None:
                    payload["provider"] = claimed
                self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                                      "notifyType": "error",
                                      "message": self.ad.PROVIDER_ERROR_PREFIX
                                      + json.dumps(payload, ensure_ascii=False)}, ctx)
                self.assertEqual(ctx["_request_failure"]["provider"], expected)

    def test_host_declares_notice_support_to_extensions(self):
        self.assertEqual(self.ad.spawn_env({})["CAROLINE_PROVIDER_NOTICES"], "1")

    def test_malformed_error_notification_is_ignored(self):
        ctx = self.ctx(); before = len(self.bus.events)
        for value in ("not-json", "[]", '{"code":"bad code","message":"x"}', '{"code":"NETWORK"}'):
            self.ad.handle_event({"type": "extension_ui_request", "method": "notify",
                                  "notifyType": "error",
                                  "message": self.ad.PROVIDER_ERROR_PREFIX + value}, ctx)
        self.assertNotIn("_request_failure", ctx)
        self.assertNotIn("engine_error", ctx)
        self.assertEqual(len(self.bus.events), before)


if __name__ == "__main__":
    unittest.main()
