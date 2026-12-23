"""引擎有没有新版本(2026-08-21)。

改之前 Caroline 对这件事完全无感:`available()` 只是 `shutil.which(bin)`,答的是「装没装」;
manifest 里 kind=engine 的几条只有 install、没有 min,连比对的对象都没有;`caroline deps`
读得出本机版本却从不问上游,而且只有命令行入口。人知道引擎更新了,靠的是在终端里跑它时
它自己提示。

补上的是「问上游」这一步:结果挂到输入框上方那条系统信息,类别词写「更新」。
形状照 system/api.py 的内网登录态——请求只读缓存立刻回,`npm view`(本机实测 0.7~3.7 秒)
放后台线程。
"""
import os
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path

import _srcmap
from unittest import mock

ROOT = os.path.abspath(os.path.join(os.path.dirname(__file__), "..", ".."))
LIB = os.path.join(ROOT, "caroline", "lib")
if LIB not in sys.path:
    sys.path.insert(0, LIB)
_argv = sys.argv
sys.argv = ["ui_server.py", os.path.join(ROOT, "frontend"), "7999", "7998", ROOT]
try:
    import engine_updates as eu  # noqa: E402
finally:
    sys.argv = _argv

CHAT = _srcmap.chat_src()
CSS = open(os.path.join(ROOT, "frontend", "style.css"), encoding="utf-8").read()


class Compare(unittest.TestCase):
    def test_按段比不按字符串比(self):
        """'0.9.0' > '0.10.0' 是字符串比的结果,那会把旧版当成新版。"""
        self.assertTrue(eu._newer("0.10.0", "0.9.0"))
        self.assertFalse(eu._newer("0.9.0", "0.10.0"))

    def test_段数不同补零(self):
        self.assertTrue(eu._newer("1.2", "1.1.9"))
        self.assertFalse(eu._newer("1.2", "1.2.0"))

    def test_prerelease_probe_does_not_break_version_comparison(self):
        self.assertTrue(eu._newer('0.155.0', '0.154.0-beta.1'))
        self.assertFalse(eu._newer('0.155.0', '0.156.0-beta.1'))

    def test_相同不算新(self):
        self.assertFalse(eu._newer("1.18.19", "1.18.19"))

    def test_缺一边就不判(self):
        """查不到上游版本时不能说「有新版本」,也不能说「已是最新」。"""
        self.assertFalse(eu._newer("", "1.0"))
        self.assertFalse(eu._newer("1.0", ""))

    def test_从各家的_version_输出里取得出版本(self):
        """五家的输出格式各不相同,都是本机实跑抄下来的。"""
        for out, want in [("2.1.235 (Claude Code)", "2.1.235"),
                          ("codex-cli 0.147.0", "0.147.0"),
                          ("tool 0.201.4(internal edition)", "0.201.4"),
                          ("1.18.19", "1.18.19"),
                          ("0.84.2", "0.84.2")]:
            self.assertEqual(eu._ver(out), want, out)


class Status(unittest.TestCase):
    def setUp(self):
        # 上一条用例起的后台线程可能还在跑,它跑完会往 _cache 里写。只清不等的话,
        # 下一条用例读到的是它写进去的那一份,于是「该起一轮探测」变成「命中缓存不起」
        # ——单跑绿、连着跑红(2026-08-22 实见)。
        for _ in range(200):
            if not eu._busy:
                break
            time.sleep(0.02)
        eu._cache.clear()
        eu._busy.clear()

    tearDown = setUp

    def test_第一次立刻回_不等网络(self):
        slow = threading.Event()
        with mock.patch.object(eu, "_latest", lambda *a, **k: (slow.wait(30), "9.9.9")[1]):
            t = time.perf_counter()
            got = eu.status("codex")
            d = time.perf_counter() - t
        self.assertLess(d, 0.2, "请求线程等了 npm view")
        self.assertEqual(got, {}, "还没查出来就该回空,不该替它下结论")
        slow.set()

    def test_查完之后读得到(self):
        with mock.patch.object(eu, "_latest", return_value='0.999.0') as latest, \
                mock.patch("check_deps.probe", lambda n: (True, "0.147.0")):
            eu.status("codex")
            for _ in range(100):
                if eu._cache.get("codex"):
                    break
                time.sleep(0.02)
            got = eu.status("codex", eu.install_cmd(ROOT, 'codex'))
        latest.assert_called_once_with('@openai/codex', '')
        self.assertTrue(got["hasUpdate"])
        self.assertEqual((got["have"], got["latest"]), ("0.147.0", '0.999.0'))
        self.assertTrue(got["how"].endswith('@openai/codex'))

    @unittest.skipIf(os.name == 'nt', 'POSIX standalone symlink layout')
    def test_codex独立安装包用自带update_不走npm(self):
        """npm 会在已存在的 ~/.local/bin/codex 上报 EEXIST（2026-11-17 复现）。"""
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            pkg = os.path.join(root, '.codex', 'packages', 'standalone', '0.159.2-aarch64-apple-darwin')
            os.makedirs(os.path.join(pkg, 'bin'))
            entry = os.path.join(pkg, 'bin', 'codex')
            open(entry, 'w').close()
            open(os.path.join(pkg, 'codex-package.json'), 'w').close()
            link = os.path.join(root, '.local', 'bin', 'codex')
            os.makedirs(os.path.dirname(link))
            os.symlink(entry, link)
            with mock.patch.object(eu.shutil, 'which', return_value=link), \
                    mock.patch('check_deps.probe', side_effect=[(True, '0.159.2'), (True, '0.160.0')]), \
                    mock.patch.object(eu.subprocess, 'run', return_value=mock.Mock(
                        stdout=b'', stderr=b'', returncode=0)) as run:
                result = eu.run_update(ROOT, 'codex')
                shown = eu.update_cmd(ROOT, 'codex')
            self.assertTrue(result['ok'])
            self.assertEqual(run.call_args.args[0], [link, 'update'])
            self.assertEqual(result['cmd'], shown)
            self.assertNotIn('npm', shown)

    def test_codex_update_does_not_pin_an_executable_version(self):
        with mock.patch.object(eu, '_standalone_argv', return_value=None), \
                mock.patch.object(eu.shutil, 'which', return_value='/prefix/bin/codex'), \
                mock.patch.object(eu, '_owning_prefix', return_value='/prefix'), \
                mock.patch('cli_path.which', return_value='/prefix/bin/npm'), \
                mock.patch('check_deps.probe', side_effect=[(True, '0.159.2'), (True, '0.160.0')]), \
                mock.patch.object(eu.subprocess, 'run', return_value=mock.Mock(
                stdout=b'', stderr=b'', returncode=0)) as run:
            result = eu.run_update(ROOT, 'codex')
        self.assertTrue(result['ok'])
        self.assertTrue(run.call_args.args[0][-1].endswith('@openai/codex'))

    @unittest.skipIf(os.name == 'nt', 'POSIX npm symlink and bin-prefix layout')
    def test_npm更新用引擎所属前缀且不经登录shell(self):
        """bash -l 会落到 x86_64 node（Bad CPU type）；更新必须落到正在使用的那份安装。"""
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            prefix = os.path.join(os.path.realpath(root), 'nvm', 'v24')
            pkg = os.path.join(prefix, 'lib', 'node_modules', '@earendil-works', 'pi-coding-agent')
            os.makedirs(os.path.join(pkg, 'dist'))
            os.makedirs(os.path.join(prefix, 'bin'))
            entry = os.path.join(pkg, 'dist', 'cli.js')
            open(entry, 'w').close()
            os.symlink(entry, os.path.join(prefix, 'bin', 'pi'))
            npm = os.path.join(prefix, 'bin', 'npm')
            open(npm, 'w').close()
            os.chmod(npm, 0o755)
            with mock.patch.object(eu.shutil, 'which', return_value=os.path.join(prefix, 'bin', 'pi')), \
                    mock.patch('check_deps.probe', side_effect=[(True, '1.0.0'), (True, '1.1.0')]), \
                    mock.patch.object(eu.subprocess, 'run', return_value=mock.Mock(
                        stdout=b'', stderr=b'', returncode=0)) as run:
                shown = eu.update_cmd(ROOT, 'pi')
                result = eu.run_update(ROOT, 'pi')
            self.assertEqual(shown, result['cmd'])
            self.assertIn('1.0.0 → 1.1.0', result['out'])
            argv = run.call_args.args[0]
            self.assertTrue(result['ok'])
            self.assertEqual(argv[0], npm)
            self.assertEqual(argv[argv.index('--prefix') + 1], prefix)
            self.assertNotIn('bash', argv)
            self.assertTrue(run.call_args.kwargs['env']['PATH'].startswith(os.path.join(prefix, 'bin') + os.pathsep))

    @unittest.skipIf(os.name == 'nt', 'POSIX npm prefix')
    def test_external_symlink_updates_real_owner_and_verifies_version(self):
        from pathlib import Path
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            base = Path(root).resolve()
            prefix = base / 'tool versions' / 'old'
            entry = prefix / 'lib/node_modules/@openai/codex/bin/codex.js'
            entry.parent.mkdir(parents=True)
            entry.write_text('#!/bin/sh\necho codex-cli 0.172.0\n')
            entry.chmod(0o755)
            link = base / 'bin/codex'
            link.parent.mkdir()
            link.symlink_to(entry)
            npm = base / 'bin/npm'
            npm.write_text('#!/bin/sh\nexit 0\n')
            npm.chmod(0o755)
            with mock.patch.dict(os.environ, {'PATH': str(link.parent)}):
                shown = eu.update_cmd(ROOT, 'codex')
                self.assertIn(str(prefix), shown)
                failed = eu.run_update(ROOT, 'codex')
                self.assertEqual(failed['cmd'], shown)
                self.assertFalse(failed['ok'])  # npm 返回 0 但生效版本没变
                self.assertIn('0.172.0 → 0.172.0', failed['out'])
                npm.write_text('#!/bin/sh\n[ "$3" = --prefix ] || exit 1\n'
                               'printf "#!/bin/sh\\necho codex-cli 0.177.4\\n" > "$4/lib/node_modules/@openai/codex/bin/codex.js"\n')
                result = eu.run_update(ROOT, 'codex')
                self.assertTrue(result['ok'], result)
                self.assertIn('0.172.0 → 0.177.4', result['out'])

    def test_unknown_install_does_not_install_elsewhere(self):
        with mock.patch.object(eu, '_owning_prefix', return_value=''), \
                mock.patch.object(eu.shutil, 'which', return_value='/unknown/bin/pi'), \
                mock.patch.object(eu.subprocess, 'run') as run:
            self.assertEqual(eu.update_cmd(ROOT, 'pi'), '')
            self.assertFalse(eu.run_update(ROOT, 'pi')['ok'])
            run.assert_not_called()

    @unittest.skipIf(os.name == 'nt', 'POSIX Claude native layout')
    def test_claude_native_keeps_original_data_home(self):
        with mock.patch.object(eu.shutil, 'which', return_value='/other/claude/versions/2.1.1'), \
                mock.patch.dict(os.environ, {'XDG_DATA_HOME': '/elsewhere'}):
            argv, env = eu._plan(eu.install_cmd(ROOT, 'claude'), 'claude')
            self.assertEqual(argv, ['/other/claude/versions/2.1.1', 'update'])
            self.assertEqual(env['XDG_DATA_HOME'], '/other')
            self.assertIn('XDG_DATA_HOME=/other', eu.update_cmd(ROOT, 'claude'))

    @unittest.skipIf(os.name == 'nt', 'POSIX Claude native layout')
    def test_claude_native_app_bundle_layout_can_update(self):
        """2.1.355 起版本入口链接到 versions/bundles 内的 claude.app，仍属同一份原生安装。"""
        with tempfile.TemporaryDirectory() as tmp:
            home = Path(tmp).resolve() / 'share'
            versions = home / 'claude' / 'versions'
            binary = versions / 'bundles/2.1.355@abc.def/claude.app/Contents/MacOS/claude'
            binary.parent.mkdir(parents=True)
            binary.write_text('')
            (versions / '2.1.355').symlink_to(binary)
            entry = Path(tmp) / 'claude'
            entry.symlink_to(versions / '2.1.355')
            with mock.patch.object(eu.shutil, 'which', return_value=str(entry)):
                argv, env = eu._plan(eu.install_cmd(ROOT, 'claude'), 'claude')
            self.assertEqual(argv, [str(entry), 'update'])
            self.assertEqual(env['XDG_DATA_HOME'], str(home))

    @unittest.skipIf(os.name == 'nt', 'POSIX Claude native layout')
    def test_claude_outside_native_versions_is_not_updated(self):
        for path in ('/opt/claude.app/Contents/MacOS/claude', '/opt/other/versions/2.1.355',
                     '/opt/claude/versions-old/2.1.355'):
            with mock.patch.object(eu.shutil, 'which', return_value=path):
                self.assertEqual(eu.update_cmd(ROOT, 'claude'), '', path)

    def test_cached_target_checks_active_version_before_and_after_install(self):
        with mock.patch.object(eu.shutil, 'which', return_value='/prefix/bin/pi'), \
                mock.patch.object(eu, '_plan', return_value=(['npm'], {})), \
                mock.patch('check_deps.probe', side_effect=[(True, '1.0.0'), (True, '1.1.0'), (True, '1.2.0')]), \
                mock.patch.object(eu.subprocess, 'run', return_value=mock.Mock(
                    stdout=b'', stderr=b'', returncode=0)) as run:
            eu._cache['pi'] = {'latest': '1.2.0'}
            self.assertFalse(eu.run_update(ROOT, 'pi')['ok'])
            eu._cache['pi'] = {'latest': '1.2.0'}
            self.assertTrue(eu.run_update(ROOT, 'pi')['ok'])
            run.assert_called_once()

    def test_stale_probe_cannot_overwrite_new_version(self):
        with mock.patch('check_deps.probe', return_value=(True, '1.0.0')), \
                mock.patch.object(eu, '_latest', return_value='1.1.0'):
            eu._refresh('pi', eu._generation.get('pi', 0) - 1)
        self.assertNotIn('pi', eu._cache)

    def test_pi查询和安装都显式走公共源(self):
        registry = 'https://registry.npmjs.org/'
        self.assertEqual(eu.NPM['pi'][1], registry)
        with mock.patch.object(eu, "_latest", return_value='0.86.0') as latest, \
                mock.patch("check_deps.probe", lambda n: (True, "0.85.1")):
            eu.status("pi")
            for _ in range(100):
                if eu._cache.get("pi"):
                    break
                time.sleep(0.02)
        latest.assert_called_once_with('@earendil-works/pi-coding-agent', registry)
        self.assertIn('--registry=' + registry, eu.install_cmd(ROOT, 'pi'))

    def test_已是最新不带更新命令(self):
        with mock.patch.object(eu, "_latest", lambda *a, **k: "1.18.19"), \
                mock.patch("check_deps.probe", lambda n: (True, "1.18.19")):
            eu.status("claude")
            for _ in range(100):
                if eu._cache.get("claude"):
                    break
                time.sleep(0.02)
            got = eu.status("claude", "claude update")
        self.assertFalse(got["hasUpdate"])
        self.assertNotIn("how", got)

    def test_同时只查一轮(self):
        """八次并发打开设置页不该起八个探测——那正是把探测命令打爆的那一路。

        check_deps.probe 一并换掉:它真去跑 `codex --version`,冷启动那一次要好几秒,
        上一条用例的后台线程因此拖到本用例开始之后才写缓存,于是这里读到「不 stale」、
        一轮探测都不起(冷跑红、连着跑绿,2026-08-22 实见)。
        """
        n = []
        gate = threading.Event()
        def latest(*a, **k):
            n.append(1); gate.wait(10); return "9.9.9"
        eu._cache.clear(); eu._busy.clear()
        with mock.patch("check_deps.probe", lambda e: (True, "0.1.0")), \
                mock.patch.object(eu, "_latest", latest):
            ths = [threading.Thread(target=lambda: eu.status("codex")) for _ in range(8)]
            for t in ths: t.start()
            for t in ths: t.join(5)
            time.sleep(0.1)
            self.assertEqual(sum(n), 1, "起了 %d 轮 npm view" % sum(n))
            gate.set()

    def test_查炸了不把_busy_卡住(self):
        def boom(*a, **k):
            raise RuntimeError("网络断了")
        with mock.patch.object(eu, "_latest", boom), \
                mock.patch("check_deps.probe", lambda n: (True, "1.0.0")):
            eu.status("codex")
            for _ in range(100):
                if "codex" not in eu._busy:
                    break
                time.sleep(0.02)
        self.assertNotIn("codex", eu._busy)

    def test_每个能查的引擎都有安装命令(self):
        """更新命令进详情供人抄走;缺了那一条,提示就只剩「有新版本」而没有下一步。"""
        for e in eu.NPM:
            self.assertTrue(eu.install_cmd(ROOT, e), e + " 在 manifest 里没有 install")

    @unittest.skipIf(os.name == 'nt', 'POSIX symlink layout')
    def test_终端手动升级后立即作废旧本机版本缓存且复用未过期远端版本(self):
        """外部执行 npm i -g 或 codex update 时，不能继续用 6 小时缓存误报旧版本。"""
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            prefix = os.path.join(root, 'nvm', 'v24')
            pkg = os.path.join(prefix, 'lib', 'node_modules', '@earendil-works', 'pi-coding-agent')
            os.makedirs(os.path.join(pkg, 'dist', 'bundle'))
            os.makedirs(os.path.join(prefix, 'bin'))
            entry = os.path.join(pkg, 'dist', 'bundle', 'cli.js')
            pkg_json = os.path.join(pkg, 'package.json')
            with open(entry, 'w', encoding='utf-8') as f:
                f.write('// 1.9.1\n')
            with open(pkg_json, 'w', encoding='utf-8') as f:
                f.write('{"version":"1.9.1"}\n')
            link = os.path.join(prefix, 'bin', 'pi')
            os.symlink(entry, link)

            ver = ['1.9.1']
            with mock.patch.object(eu.shutil, 'which', return_value=link), \
                    mock.patch.object(eu, '_latest', return_value='1.10.0') as latest, \
                    mock.patch('check_deps.probe', side_effect=lambda n: (True, ver[0])):
                eu.status('pi')
                for _ in range(100):
                    if eu._cache.get('pi') and 'pi' not in eu._busy:
                        break
                    time.sleep(0.02)
                first_at = eu._cache['pi']['at']
                got1 = eu.status('pi', 'pi update')
                self.assertTrue(got1['hasUpdate'])
                self.assertEqual(got1['have'], '1.9.1')

                ver[0] = '1.10.0'
                with open(pkg_json, 'w', encoding='utf-8') as f:
                    f.write('{"version":"1.10.0","updated":true}\n')
                with open(entry, 'w', encoding='utf-8') as f:
                    f.write('// 1.10.0 updated\n')

                mid = eu.status('pi', 'pi update')
                self.assertEqual(mid, {})
                for _ in range(100):
                    if eu._cache.get('pi', {}).get('have') == '1.10.0' and 'pi' not in eu._busy:
                        break
                    time.sleep(0.02)
                got2 = eu.status('pi', 'pi update')
            self.assertFalse(got2['hasUpdate'])
            self.assertEqual((got2['have'], got2['latest']), ('1.10.0', '1.10.0'))
            self.assertNotIn('how', got2)
            latest.assert_called_once_with('@earendil-works/pi-coding-agent', 'https://registry.npmjs.org/')
            self.assertEqual(eu._cache['pi']['at'], first_at)

    @unittest.skipIf(os.name == 'nt', 'POSIX symlink layout')
    def test_独立安装包切换符号链接目标后立即重测本机版本(self):
        import tempfile
        with tempfile.TemporaryDirectory() as root:
            root = os.path.realpath(root)
            r1 = os.path.join(root, 'releases', '0.175.0', 'bin')
            r2 = os.path.join(root, 'releases', '0.177.3', 'bin')
            os.makedirs(r1); os.makedirs(r2)
            b1 = os.path.join(r1, 'codex'); b2 = os.path.join(r2, 'codex')
            open(b1, 'w').close(); open(b2, 'w').close()
            link = os.path.join(root, 'bin', 'codex')
            os.makedirs(os.path.dirname(link))
            os.symlink(b1, link)

            ver = ['0.175.0']
            with mock.patch.object(eu.shutil, 'which', return_value=link), \
                    mock.patch.object(eu, '_latest', return_value='0.177.3') as latest, \
                    mock.patch('check_deps.probe', side_effect=lambda n: (True, ver[0])):
                eu.status('codex')
                for _ in range(100):
                    if eu._cache.get('codex') and 'codex' not in eu._busy:
                        break
                    time.sleep(0.02)
                self.assertTrue(eu.status('codex')['hasUpdate'])

                os.unlink(link)
                os.symlink(b2, link)
                ver[0] = '0.177.3'

                self.assertEqual(eu.status('codex'), {})
                for _ in range(100):
                    if eu._cache.get('codex', {}).get('have') == '0.177.3' and 'codex' not in eu._busy:
                        break
                    time.sleep(0.02)
                got = eu.status('codex')
            self.assertFalse(got['hasUpdate'])
            self.assertEqual(got['have'], '0.177.3')
            latest.assert_called_once_with('@openai/codex', '')


class Notice(unittest.TestCase):
    def test_更新通知与环境提示各有入口(self):
        self.assertIn('hsEnvironmentSnapshot(v, cf.environment, cf.environment_revision);\n    }\n    hsUpdateNotice(v, cf.update);', CHAT)
        self.assertIn('class="hs-model-status" hidden aria-expanded="false"', CHAT)

    def test_没有新版本就不出更新提示(self):
        self.assertIn('if (!up.hasUpdate) {', CHAT)
        self.assertIn('v.modelVersion.state === "update") v.modelVersion = null;', CHAT)

    def test_关掉之后相同版本不再提(self):
        self.assertIn('_hsUpdateMuted.add(notice.updateKey)', CHAT)
        self.assertIn('if (_hsUpdateMuted.has(key)) return;', CHAT)

    def test_更新命令进详情(self):
        i = CHAT.index("function hsUpdateNotice")
        self.assertIn("details: up.how", CHAT[i:i + 800])

    def test_灰底只留给模型旁浮层(self):
        # 2026-12-14 输入框上方的阻断提示也去掉底色，只剩模型旁浮层使用 --hs-notice-bg。
        self.assertEqual(CSS.count('background: var(--hs-notice-bg);'), 1)
        self.assertNotIn('.hs-page .hs-env.update .hs-env-k', CSS)


class Config(unittest.TestCase):
    def test_config_带出来(self):
        src = _srcmap.ui_server_src()
        self.assertIn('"update": _engine_update(engine_name),', src)
        self.assertIn("def _engine_update(name):", src)


if __name__ == "__main__":
    unittest.main()
