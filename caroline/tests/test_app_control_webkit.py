"""显式运行 DESK_WEBKIT_TESTS=1 pytest ...；只加载本地 WKWebView fixture。"""
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import unittest
import pytest

ROOT = Path(__file__).resolve().parents[2]


@unittest.skipUnless(sys.platform == 'darwin' and shutil.which('swiftc')
                     and os.environ.get('DESK_WEBKIT_TESTS') == '1', '需显式启用 macOS WebKit 测试')
@pytest.mark.desktop
class WebKitWait(unittest.TestCase):
    def test_blank_delayed_navigation_and_failed_load(self):
        source = (ROOT / 'desktop/native/main.swift').read_text(encoding='utf-8')
        methods = []
        for name in ('runBrowserAdapter', 'waitForPageSettled', 'updateBrowserNavigation'):
            start = source.index('    private func ' + name + '(')
            methods.append(source[start:source.index('\n    }', start) + 6])
        fixture = Path(__file__).parent / 'fixtures/app_control_navigation_webkit.swift'
        with tempfile.TemporaryDirectory(prefix='navigation-fixture-') as tmp:
            main = Path(tmp) / 'main.swift'
            main.write_text(fixture.read_text(encoding='utf-8').replace(
                '    // INSERT_PRODUCTION_METHODS', '\n'.join(methods)), encoding='utf-8')
            binary = str(Path(tmp) / 'navigation')
            build = subprocess.run(['swiftc', str(main), '-o', binary], capture_output=True, text=True, timeout=90)
            self.assertEqual(build.returncode, 0, build.stderr)
            result = subprocess.run([binary, str(ROOT / 'desktop/shared/js/app-control-dom.js')],
                                    capture_output=True, text=True, timeout=35)
            self.assertEqual(result.returncode, 0, result.stderr)
            self.assertEqual(result.stdout.strip(), 'navigation-ok')

    def test_real_approval_revalidation_and_visible_locators(self):
        with tempfile.TemporaryDirectory(prefix='desk-approval-fixture-') as tmp:
            binary = str(Path(tmp) / 'approval-fixture')
            subprocess.run(['swiftc', str(Path(__file__).parent / 'fixtures/app_control_revalidate_webkit.swift'),
                            '-o', binary], check=True, capture_output=True, text=True, timeout=90)
            result = subprocess.run([binary, str(ROOT / 'desktop/native/main.swift')],
                                    capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)
            cases = json.loads(result.stdout)
            self.assertEqual(len(cases), 10)
            self.assertEqual(cases[0]['result'], 'ok')
            self.assertEqual(cases[6]['result'], 'locator_ambiguous')

    def test_real_dom_conditions(self):
        with tempfile.TemporaryDirectory(prefix='desk-wait-fixture-') as tmp:
            binary = str(Path(tmp) / 'wait-fixture')
            subprocess.run(['swiftc', str(Path(__file__).parent / 'fixtures/app_control_wait_webkit.swift'),
                            '-o', binary], check=True, capture_output=True, text=True, timeout=90)
            result = subprocess.run([binary, str(ROOT / 'desktop/native/main.swift')],
                                    capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)
            cases = json.loads(result.stdout)
            self.assertEqual(len(cases), 6)
            self.assertEqual(cases[0]['result'], 'ok')
            self.assertEqual(cases[2]['result'], 'wait_aborted')
            self.assertEqual(cases[3]['result'], 'resource_changed')

    def test_real_custom_controls_and_occlusion(self):
        with tempfile.TemporaryDirectory(prefix='desk-controls-fixture-') as tmp:
            binary = str(Path(tmp) / 'controls-fixture')
            subprocess.run(['swiftc', str(Path(__file__).parent / 'fixtures/app_control_controls_webkit.swift'),
                            '-o', binary], check=True, capture_output=True, text=True, timeout=90)
            result = subprocess.run([binary, str(ROOT / 'desktop/native/main.swift')],
                                    capture_output=True, text=True, timeout=40)
            self.assertEqual(result.returncode, 0, result.stderr)
            cases = json.loads(result.stdout)
            self.assertTrue(all(row['result'] == 'ok' for row in cases), cases)
