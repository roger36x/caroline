"""引擎有没有新版本。

Caroline 此前对这件事完全无感:`available()` 只是 `shutil.which(bin)`,答的是「装没装」;
manifest 里 kind=engine 的四条只有 install、没有 min,所以连比对的对象都没有;而
`caroline deps` 读得出本机版本,却从不问上游,且只有命令行入口。人知道引擎更新了,
靠的是在终端里跑它时它自己提示(2026-08-21 与用户核过)。

这里补上「问上游」这一步,结果挂到输入框上方那条系统信息(见 app-chat.js 的 hsEnvironment)。

形状照 system/api.py 的内网登录态:请求只读缓存立刻回,真正去问 npm 的活在后台线程里。
理由相同——`npm view` 是网络调用,本机实测 0.7~3.7 秒,阻塞在请求线程上就是每次开会话
都付一遍。TTL 取 6 小时:引擎发版以天计,查得再勤也没有新东西。

不在名单里的引擎宁可不报,也不猜一个包名——猜错会稳定地报一个假的「有新版本」。
"""
import json
import os
import re
import shlex
import shutil
import subprocess
import threading
import time

#: 引擎 → (npm 包名, registry)。registry 留空用默认源。
#: 版本以 npm 为准而不是各家自己的 install 脚本:脚本要跑起来才知道版本,而 npm view 只问不装。
#: claude 的分发是 install.sh,但同一版本同时发在 npm 上(2026-08-21 核对:本机 2.1.235,
#: npm 上 2.1.238,量级与发布节奏对得上)。
NPM = {
    "claude": ("@anthropic-ai/claude-code", ""),
    "codex": ("@openai/codex", ""),
    # Pi 是公开 npm 包。不要继承机器默认源：内网镜像可能先同步 packument、后同步 tarball，
    # 此时 `npm view` 会报有新版本，但安装稳定 404（2026-09-20 的 telemetry 0.86.0）。
    "pi": ("@earendil-works/pi-coding-agent", "https://registry.npmjs.org/"),
}

TTL = 6 * 3600        # 结果保鲜期
WAIT = 30             # 给每次 npm view 的上限(本机实测最慢 3.7 秒,留足余量)
_cache = {}           # engine → {"have", "latest", "at", "fp"}
_lock = threading.Lock()
_busy = set()
_updating = set()
_generation = {}  # 升级前启动的后台探测不能把旧版本写回缓存


def _stat_key(path):
    if not path:
        return None
    try:
        st = os.stat(path)
        return (st.st_mtime_ns, st.st_size, st.st_ino)
    except OSError:
        return None


def _binary_fingerprint(engine):
    """本机引擎可执行文件的轻量指纹（纯 stat，不启子进程）。

    用于识别在终端手动升级（npm install -g、codex update、claude 替换版本等），
    避免 6 小时内存缓存继续展示升级前的旧本机版本与过期更新提示。
    """
    found = shutil.which(engine) or ""
    if not found:
        return ("", "", None, None)
    try:
        real = os.path.realpath(found)
    except OSError:
        real = found
    pkg_stat = None
    pkg = NPM.get(engine, ("", ""))[0]
    if pkg:
        rel_pkg = os.path.join("node_modules", *pkg.split("/"))
        marker = os.sep + rel_pkg + os.sep
        idx = real.find(marker)
        pkg_json = (os.path.join(real[:idx + len(marker)], "package.json") if idx >= 0
                    else os.path.join(os.path.dirname(real), rel_pkg, "package.json"))
        pkg_stat = _stat_key(pkg_json)
    return (found, real, _stat_key(real), pkg_stat)


def _ver(s):
    m = re.search(r"(\d+\.\d+(?:\.\d+)?)", str(s or ""))
    return m.group(1) if m else ""


def _newer(a, b):
    """a 是否比 b 新。按数字分段比,段数不同的短的那个补零。"""
    a, b = _ver(a), _ver(b)
    if not a or not b:
        return False
    pa = [int(x) for x in a.split(".")]
    pb = [int(x) for x in b.split(".")]
    n = max(len(pa), len(pb))
    pa += [0] * (n - len(pa))
    pb += [0] * (n - len(pb))
    return pa > pb


def _latest(pkg, registry=""):
    cmd = ["npm", "view", pkg, "version"]
    if registry:
        cmd += ["--registry", registry]
    try:
        r = subprocess.run(cmd, capture_output=True, text=True, timeout=WAIT)
    except Exception:
        return ""
    # 判定只看输出不看 returncode:本进程有 SIGCHLD 收割器,rc 两个方向都不可信(同 deskcfg 的注释)
    return _ver((r.stdout or "").strip().splitlines()[-1] if (r.stdout or "").strip() else "")


def _refresh(engine, generation, reuse_latest="", latest_at=0.0):
    have = ""
    latest = reuse_latest
    fp = _binary_fingerprint(engine)
    try:
        import check_deps
        _, have = check_deps.probe(engine)
        if not latest:
            pkg, reg = NPM.get(engine, ("", ""))
            if pkg:
                latest = _latest(pkg, reg)
                latest_at = time.time()
    except Exception:
        pass
    at = latest_at if (reuse_latest and latest == reuse_latest and latest_at > 0) else time.time()
    with _lock:
        _busy.discard(engine)
        if generation == _generation.get(engine, 0):
            if have or latest:
                _cache[engine] = {"have": have, "latest": latest, "at": at, "fp": fp}
            else:
                _cache.pop(engine, None)


def status(engine, install_cmd=""):
    """立刻可回的那一份;过期或本机二进制变化就顺手起一轮后台查,自己不等。

    没查出结果或本机版本已变化待重测时回空字典而不是「已是最新」或旧版本——
    那几件事不一样,界面不该替它下结论或继续展示过期提示。
    """
    engine = str(engine or "")
    if engine not in NPM:
        return {}
    cur_fp = _binary_fingerprint(engine)
    now = time.time()
    with _lock:
        row = _cache.get(engine)
        ttl_stale = not row or now - row["at"] > TTL
        fp_changed = bool(row and row.get("fp") != cur_fp)
        stale = ttl_stale or fp_changed
        if stale and engine not in _busy and engine not in _updating:
            _busy.add(engine)
            reuse_latest = row["latest"] if (fp_changed and not ttl_stale and row.get("latest")) else ""
            latest_at = row["at"] if reuse_latest else 0.0
            threading.Thread(target=_refresh,
                             args=(engine, _generation.get(engine, 0), reuse_latest, latest_at),
                             daemon=True, name="engine-update-" + engine).start()
    if not row or fp_changed:
        return {}
    out = {"engine": engine, "have": row["have"], "latest": row["latest"],
           "hasUpdate": _newer(row["latest"], row["have"])}
    if out["hasUpdate"] and install_cmd:
        out["how"] = install_cmd
    return out


def install_cmd(repo_root, engine):
    """manifest 里那条安装命令。单一源:与 `caroline install` 用的是同一份声明。"""
    try:
        import check_deps
        for r in check_deps.parse_reqs(repo_root):
            if r.get("kind") == "engine" and r.get("name") == engine:
                return (r.get("install") or "").strip()
    except Exception:
        pass
    return ""

def _owning_prefix(engine):
    """当前生效的引擎装在哪个 npm 前缀下；不是 npm 全局包时返回空串。

    版本探测走后端 PATH 上的同名命令，更新必须落到同一处；否则装到别处，界面仍报旧版本。
    """
    pkg = NPM.get(engine, ("", ""))[0]
    found = shutil.which(engine)
    if not (pkg and found):
        return ""
    real = os.path.realpath(found)
    if os.name == 'nt':
        # Windows 的 npm 全局入口是前缀根目录下的 .cmd，不是指向包的符号链接。
        prefix = os.path.dirname(real)
        manifest = os.path.join(prefix, 'node_modules', *pkg.split('/'), 'package.json')
        return prefix if os.path.isfile(manifest) else ''
    marker = os.sep + os.path.join("lib", "node_modules", *pkg.split("/")) + os.sep
    i = real.find(marker)
    return real[:i] if i > 0 else ""


def _npm_argv(cmd, engine):
    """把 manifest 的 npm 安装命令落成可直接执行的 argv 与 PATH；不是 npm 命令返回 None。

    不经登录 shell：`bash -l` 读的是 bash 配置，用户在 zsh 里配的 nvm 不生效，PATH 会落到
    /usr/local/bin 的 x86_64 node，在没有 Rosetta 的 Apple 芯片上报 Bad CPU type
    （2026-10-15 实测），配置里其他命令的报错也会混进输出。这里改用拥有该引擎的前缀里的
    npm；找不到时用 Caroline 解析到的 npm。node 取 npm 同目录，保证 `env node` 与 npm 同架构。
    """
    prefix = _owning_prefix(engine)
    if not prefix:
        return None  # 不能证明安装归属时，不往 manifest 的默认目录另装一份。
    if engine == 'claude':
        # manifest 声明的是新装原生版，已有 npm 安装不能切换渠道。
        words = ['npm', 'i', '-g', '--prefix', prefix, NPM[engine][0]]
    else:
        words = shlex.split(cmd)
    if not words or words[0] != 'npm' or '--prefix' not in words:
        return None
    npm = os.path.join(prefix, 'npm.cmd') if os.name == 'nt' else os.path.join(prefix, 'bin', 'npm')
    if not (npm and os.access(npm, os.X_OK)):
        import cli_path
        npm = cli_path.which("npm") or ""
    if not npm:
        return None
    k = words.index('--prefix')
    if k + 1 >= len(words):
        return None
    words[k + 1] = prefix
    env = dict(os.environ)
    env["PATH"] = os.path.dirname(os.path.abspath(npm)) + os.pathsep + env.get("PATH", "")
    return [npm] + words[1:], env


#: 引擎自带的更新子命令。只在当前生效的命令属于该引擎的独立安装包时使用。
SELF_UPDATE = {"codex": ["update"]}


def _standalone_argv(engine):
    """当前生效的引擎是官方独立安装包时，返回它自带的更新命令；否则返回 None。

    Codex 官方安装脚本把程序放在 ~/.codex/packages/standalone/<版本>/，再把
    ~/.local/bin/codex 链接过去。此时按 manifest 跑 `npm i -g --prefix ~/.local` 会因
    bin/codex 已存在而报 EEXIST（2026-11-17 复现）；即使强行覆盖，也会把安装方式改成 npm。
    独立安装包的目录里有 codex-package.json，以此识别，并交给 `codex update` 更新同一份安装。
    """
    sub = SELF_UPDATE.get(engine)
    found = shutil.which(engine)
    if not (sub and found) or _owning_prefix(engine):
        return None
    real = os.path.realpath(found)
    d = os.path.dirname(real)
    for _ in range(3):
        if os.path.isfile(os.path.join(d, engine + "-package.json")):
            return [found] + sub
        d = os.path.dirname(d)
    return None


def _claude_data_home(real):
    """Claude 原生安装所属的数据根；实际路径不在 claude/versions 下时返回空串。

    2.1.355 起 macOS 版本入口链接到 versions/bundles/<版本>/claude.app/Contents/MacOS/claude，
    之前程序直接放在 versions/ 下。逐级向上找，不依赖程序在其中的深度。
    """
    d = os.path.dirname(real)
    while d != os.path.dirname(d):
        parent = os.path.dirname(d)
        if os.path.basename(d) == 'versions' and os.path.basename(parent) == 'claude':
            return os.path.dirname(parent)
        d = parent
    return ''


def _plan(cmd, engine):
    """只更新当前命中的安装。展示与执行走同一条路径，不回退到新装命令。"""
    if not cmd or engine not in NPM:
        return None
    own = _standalone_argv(engine)
    if own:
        return own, dict(os.environ)
    if engine == 'claude':
        found = shutil.which(engine)
        if found and not _owning_prefix(engine):
            real = os.path.realpath(found)
            home = _claude_data_home(real)
            env = dict(os.environ)
            # 原生版依据 XDG_DATA_HOME 选 versions 目录，不能继承另一个数据根。
            if home:
                env['XDG_DATA_HOME'] = home
            elif os.name != 'nt' or os.path.basename(real).lower() != 'claude.exe':
                return None
            return [found, 'update'], env
    return _npm_argv(cmd, engine)


def update_cmd(repo_root, engine):
    """界面只展示能够在当前安装位置执行的命令。"""
    plan = _plan(install_cmd(repo_root, engine), engine)
    if not plan:
        return ''
    argv, env = plan
    return _display_cmd(argv, env)


def _display_cmd(argv, env):
    if os.name == 'nt':
        return subprocess.list2cmdline(argv)
    if env.get('XDG_DATA_HOME') and env['XDG_DATA_HOME'] != os.environ.get('XDG_DATA_HOME'):
        argv = ['env', 'XDG_DATA_HOME=' + env['XDG_DATA_HOME'], *argv]
    return shlex.join(argv)


def run_update(repo_root, engine, timeout=600):
    """按引擎渠道更新；执行准入另由协议能力检查负责。→ {"ok": bool, "out": 尾部输出, "cmd": 跑的那条}。

    只用 manifest 和本模块登记的安装渠道，不接受调用方传进来的命令行或目录。
    入口和实际安装位置都要保持一致；版本更新后重新探测，不能只相信安装器退出码。

    跑完把缓存作废:界面下一次问「有没有新版本」时要看到升完的结果,而不是等 TTL 过期。
    输出只回尾部:npm 一路刷几百行进度,界面上要的是「成没成、失败那几行说了什么」。
    """
    engine = str(engine or "")
    if engine not in NPM:
        return {"ok": False, "out": "不认识这家引擎:" + engine, "cmd": ""}
    cmd = install_cmd(repo_root, engine)
    if not cmd:
        return {"ok": False, "out": "manifest 里没有这家引擎的安装命令", "cmd": ""}
    with _lock:
        if engine in _updating:
            return {'ok': False, 'out': '该引擎正在更新，请勿重复执行', 'cmd': ''}
        _updating.add(engine)
        _generation[engine] = _generation.get(engine, 0) + 1
        target = _cache.get(engine, {}).get('latest', '')
    try:
        import check_deps
        entry = shutil.which(engine)
        planned = _plan(cmd, engine)
        if not entry or not planned:
            return {'ok': False, 'out': '无法确认当前安装渠道或更新工具，未在其他目录安装', 'cmd': ''}
        argv, env = planned
        cmd = _display_cmd(argv, env)
        prefix = _owning_prefix(engine)
        _, before = check_deps.probe(engine)
        if not before or shutil.which(engine) != entry or _owning_prefix(engine) != prefix:
            return {'ok': False, 'out': '无法确认当前引擎版本或入口已变化，未执行更新', 'cmd': cmd}
        if target and not _newer(target, before):
            return {'ok': True, 'out': f'{entry}: 已是 {before}，无需重复更新', 'cmd': cmd}
        r = subprocess.run(argv, capture_output=True, timeout=timeout, env=env)
        out = (r.stdout + b'\n' + r.stderr).decode('utf-8', 'replace').strip()
        if r.returncode != 0:
            return {'ok': False, 'out': out[-1200:], 'cmd': cmd}
        # 命令退出成功不等于更新生效。重新通过后端 PATH 探测，而不是读取安装器输出。
        _, after = check_deps.probe(engine)
        verified = (shutil.which(engine) == entry and _owning_prefix(engine) == prefix
                    and _newer(after, before) and not _newer(target, after))
        detail = f'{entry}: {before} → {after or "?"}'
        if not verified:
            detail = '未验证到当前入口已升级：' + detail + (f'，目标 {target}' if target else '')
        return {'ok': verified, 'out': detail, 'cmd': cmd}
    except subprocess.TimeoutExpired:
        return {'ok': False, 'unknown': True, 'out': '更新超时，请先核对当前版本，不要重复执行', 'cmd': cmd}
    except Exception as exc:
        return {'ok': False, 'out': str(exc)[:400], 'cmd': cmd}
    finally:
        with _lock:
            _cache.pop(engine, None)
            _updating.discard(engine)
