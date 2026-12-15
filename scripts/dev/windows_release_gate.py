#!/usr/bin/env python3
"""Windows delivery regressions. Required suites must execute completely, not skip.

No provider prompts, login or production installation are performed. Each file
runs in a separate pytest process; reports contain counts, never test output.
Default runs only the 8 strict Windows delivery modules (not covered by a
strict no-skip guarantee in ordinary full regression). Pass --with-regression
when running standalone without a preceding `refactor-gate.sh full`.
"""
from __future__ import annotations

import argparse
import json
import os
from pathlib import Path
import platform
import subprocess
import sys
import tempfile

ROOT = Path(__file__).resolve().parents[2]
REQUIRED = (
    "test_pi_sdk_discovery.py",
    "test_pi_http_proxy.py",
    "test_pi_protocol_probe.py",
    "test_codex_pipe_transport.py",
    "test_shepherd_utf8_process.py",
    "test_utf8_protocol_contracts.py",
    "test_windows_native.py",
    "test_windows_long_paths.py",
)
REGRESSION = (
    "test_windows_port.py",
    "test_frontend_windows_typography.py",
    "test_frontend_files_app.py",
    "test_frontend_browser_app.py",
    "test_durable_json.py",
    "test_install_acceptance.py",
    "test_codex_appserver.py",
    "test_codex_catalog_cache.py",
    "test_pi_catalog_cache.py",
    "test_windows_release_gate.py",
    "test_windows_vm_acceptance.py",
    "test_restart_desk.py",
)


class Coverage:
    """Fail closed on empty selection, deselection, skip, xfail or teardown failure."""
    def __init__(self):
        self.collected = set()
        self.deselected = set()
        self.passed = set()
        self.skipped = set()
        self.failed = set()
        self.xfailed = set()
        self.collection_errors = 0

    def pytest_collection_finish(self, session):
        self.collected = {item.nodeid for item in session.items}

    def pytest_deselected(self, items):
        self.deselected.update(item.nodeid for item in items)

    def pytest_collectreport(self, report):
        if report.failed:
            self.collection_errors += 1

    def pytest_runtest_logreport(self, report):
        if hasattr(report, "wasxfail"):
            self.xfailed.add(report.nodeid)
        if report.skipped:
            self.skipped.add(report.nodeid)
        if report.failed:
            self.failed.add(report.nodeid)
        if report.when == "call" and report.passed:
            self.passed.add(report.nodeid)

    def result(self, exit_code, required):
        executed = bool(self.collected) and self.passed == self.collected
        clean = not (self.skipped or self.deselected or self.xfailed)
        return {
            "ok": exit_code == 0 and not self.failed and not self.collection_errors
                  and (executed and clean if required else bool(self.collected)),
            "required": required, "exit_code": int(exit_code),
            "collected": len(self.collected), "passed": len(self.passed),
            "skipped": len(self.skipped), "deselected": len(self.deselected),
            "failed": len(self.failed), "xfailed": len(self.xfailed),
            "collection_errors": self.collection_errors,
        }


def save_report(path, report):
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temporary = tempfile.mkstemp(prefix=".gate-", dir=path.parent)
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as stream:
            json.dump(report, stream, ensure_ascii=False, indent=2)
            stream.write("\n")
        os.replace(temporary, path)
    finally:
        if os.path.exists(temporary):
            os.unlink(temporary)


def worker(selector, report, required):
    import pytest
    # deskcfg parses argv at import time. No production data or workspace.
    with tempfile.TemporaryDirectory(prefix="desk-delivery-test-") as directory:
        os.environ["CAROLINE_DATA_HOME"] = str(Path(directory) / "data")
        os.environ["CAROLINE_WORKSPACE"] = str(Path(directory) / "workspace")
        sys.argv = ["test", str(ROOT / "frontend"), "0", "0", directory]
        coverage = Coverage()
        args = ["-q", "--tb=short", "--color=no", "-p", "no:cacheprovider",
                "-o", "addopts=", "-o",
                "markers=native: explicit engine test\ndesktop: explicit GUI test",
                "-W", "error::pytest.PytestUnhandledThreadExceptionWarning",
                "-W", "error::pytest.PytestUnraisableExceptionWarning",
                "-m", "not native and not desktop", selector]
        if not required and Path(selector).name == "test_install_acceptance.py":
            # POSIX signal termination semantics are not Windows TerminateProcess.
            args += ["-k", "not interrupted_cli_reaps"]
        code = pytest.main(args, plugins=[coverage])
        result = coverage.result(code, required)
        if result["ok"] and Path(selector).name == "test_pi_sdk_discovery.py":
            from shepherd.pi_connector import pi_sdk_root
            package = Path(pi_sdk_root()) / "package.json"
            result["pi_sdk"] = json.loads(package.read_text(encoding="utf-8"))["version"]
            result["node"] = subprocess.run(
                ["node", "-p", "process.versions.node"], check=True, capture_output=True,
                text=True, encoding="utf-8", timeout=10).stdout.strip()
        save_report(report, result)
        return 0 if result["ok"] else 1


def run(report_path, *, include_regression=False):
    report = {
        "schema": 1, "ok": False, "mode": "windows-delivery-offline",
        "model_requests": "not_run", "python": platform.python_version(),
        "architecture": platform.machine(), "python_utf8": sys.flags.utf8_mode,
        "suites": {},
        "limits": ["Does not verify installer, native GUI cold start, login or model access."],
    }
    if sys.platform != "win32":
        report["error"] = "Windows runner required"
        save_report(report_path, report)
        return 1
    spec = json.loads((ROOT / "caroline/lib/provision/python-runtime.json").read_text(encoding="utf-8"))
    if report["python"] != spec["version"]:
        report["error"] = "Use the product managed Python version for delivery acceptance"
        save_report(report_path, report)
        return 1
    selected = (*REQUIRED, *REGRESSION) if include_regression else REQUIRED
    with tempfile.TemporaryDirectory(prefix="desk-delivery-gate-") as directory:
        env = os.environ.copy()
        env.pop("PYTEST_ADDOPTS", None)
        env.pop("CAROLINE_NATIVE_WRITER_SESSION_ID", None)
        env.pop("CAROLINE_DESKTOP_TESTS", None)
        env["PYTHONIOENCODING"] = "utf-8"
        env["PYTHONPATH"] = os.pathsep.join(
            [str(ROOT / "caroline/lib"), str(ROOT / "caroline/tests")])
        env["PYTHONDONTWRITEBYTECODE"] = "1"
        for name in selected:
            required = name in REQUIRED
            output = Path(directory) / (name + ".json")
            argv = [sys.executable, str(Path(__file__).resolve()), "--worker",
                    str(ROOT / "caroline/tests" / name), "--report", str(output)]
            if required:
                argv.append("--required")
            try:
                proc = subprocess.run(argv, cwd=ROOT, env=env, timeout=600)
                result = json.loads(output.read_text(encoding="utf-8"))
                if proc.returncode:
                    result["ok"] = False
            except (OSError, ValueError, subprocess.TimeoutExpired) as error:
                result = {"ok": False, "required": required, "error": type(error).__name__}
            report["suites"][name] = result
            # Preserve evidence on failure; never allow a previous report to pass.
            save_report(report_path, report)
        report["ok"] = all(result["ok"] for result in report["suites"].values())
    save_report(report_path, report)
    if report["ok"]:
        _record_gate_receipt()
    return 0 if report["ok"] else 1


def _record_gate_receipt():
    """On a clean worktree pass, write .git/caroline-gate-pass.json for release --skip-gate."""
    try:
        status = subprocess.run(["git", "-C", str(ROOT), "status", "--porcelain"],
                                capture_output=True, text=True, encoding="utf-8", timeout=10)
        if status.returncode != 0 or status.stdout.strip():
            return
        git_dir = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "--git-dir"],
                                 capture_output=True, text=True, encoding="utf-8", timeout=10).stdout.strip()
        rev = subprocess.run(["git", "-C", str(ROOT), "rev-parse", "HEAD"],
                             capture_output=True, text=True, encoding="utf-8", timeout=10).stdout.strip()
        if not git_dir or not rev:
            return
        target = Path(git_dir) if Path(git_dir).is_absolute() else ROOT / git_dir
        from datetime import datetime, timezone
        save_report(target / "caroline-gate-pass.json", {
            "schema": 1, "rev": rev, "mode": "windows-delivery",
            "passed_at": datetime.now(timezone.utc).isoformat(),
        })
    except (OSError, subprocess.SubprocessError):
        pass


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--report", type=Path, required=True)
    parser.add_argument("--worker")
    parser.add_argument("--required", action="store_true")
    parser.add_argument("--with-regression", action="store_true",
                        help="Also run the 12 general regression files (for standalone runs without full gate)")
    args = parser.parse_args(argv)
    if args.worker:
        return worker(args.worker, args.report, args.required)
    return run(args.report, include_regression=args.with_regression)


if __name__ == "__main__":
    raise SystemExit(main())
