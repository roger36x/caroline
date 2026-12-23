"""整理引擎设置接口：独立进程、临时数据，不读取真实记忆。"""
import json
import os
from pathlib import Path
import subprocess
import sys

ROOT = Path(__file__).resolve().parents[2]
SCRIPT = r'''
import io, json, os, sys
ws = sys.argv[1]
sys.argv = [sys.argv[0], "cli", "0", "0", ws]
sys.path.insert(0, os.environ["LIB"])
import memory_targets
from memory import api
from memory_engine import project_memory as pm
from memory_store import _memory_root
memory_targets.choices = lambda: [{"id": "pi:a/b", "engine": "pi", "engineLabel": "Pi", "label": "B"}]

class H:
    def __init__(self, body=None):
        raw = json.dumps(body).encode() if body is not None else b""
        self.headers, self.rfile = {"Content-Length": str(len(raw))}, io.BytesIO(raw)
    def _send_json(self, body, status=200):
        self.out = (status, body)

def call(method, body=None, path="/workbench/memory-engine", q=""):
    h = H(body); assert api.owns(path, method); api.handle(h, path, q, method); return h.out

out = {"first": call("GET")}
pm.save_state(pm.state_path(_memory_root()), {"fails": 3, "last_error":
    {"ts": 5, "reason": "no-sentinel", "detail": "Not logged in", "ws": ["demo"]}})
out["failure"] = call("GET", path="/workbench/project-memory", q="domain=demo")
out["saved"] = call("POST", {"target": "pi:a/b"})
out["fails"] = pm.load_state(pm.state_path(_memory_root()))["fails"]
out["rejected"] = [call("POST", {"target": t})[0] for t in ("pi:missing", "nope", "custom", "")]
out["after"] = call("GET")[1]["target"]
print(json.dumps(out))
'''


def test_engine_setting_round_trip_and_failure_reason(tmp_path):
    ws = tmp_path / "ws"
    ws.mkdir()
    env = {k: v for k, v in os.environ.items() if not k.startswith(("CAROLINE_", "MEMORY_ENGINE_"))}
    env.update(LIB=str(ROOT / "caroline/lib"), CAROLINE_REPO_ROOT=str(ws), CAROLINE_DATA_HOME=str(tmp_path / "data"))
    done = subprocess.run([sys.executable, "-c", SCRIPT, str(ws)], env=env, cwd=str(ws),
                          capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    out = json.loads(done.stdout.strip().splitlines()[-1])
    assert out["first"][1]["target"] == "follow" and out["first"][1]["forced"] is False
    assert out["failure"][1]["items"] == [] and out["failure"][1]["failure"]["detail"] == "Not logged in"
    assert out["saved"][0] == 200 and out["saved"][1]["target"] == "pi:a/b"
    assert out["fails"] == 0
    assert out["rejected"] == [422, 422, 422, 422] and out["after"] == "pi:a/b"
