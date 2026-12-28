"""让运行中的 Claude 会话跟上钥匙串里轮换后的登录令牌。

Agent SDK 恢复会话时，把钥匙串凭证去掉 refreshToken 后复制到 `claude-resume-*`。会话不能自己
续期；而任何一个进程续期都会让旧令牌立即作废，还在用旧副本的会话随即以
`OAuth token revoked` 失败，长回合跑到一半也不例外（2026-12-25 核对：7 次失败中 5 次在回合中途）。

Claude CLI 每次请求前会重读这份副本，所以不必更换进程：令牌将到期时由 Caroline 续期，并把新令牌
写回仍在使用的副本。副本里始终没有 refreshToken，仍只有钥匙串一处能续期。
只在有登记的会话存活时运行；API Key、网关和长期令牌不经过这里。
"""
import glob
import json
import os
import secrets
import threading
import time

import claude_auth

_POLL_S = 15
_REFRESH_POLL_S = 0.25           # 续期期间盯紧钥匙串：旧令牌此刻已经作废
_LOCK = threading.Lock()
_WATCHED = {}                    # Popen → (临时目录, binary, env)
_thread = None


def _log(message):
    try:
        import deskcfg
        deskcfg.log('claude-auth', message)
    except Exception:
        pass


def _copies(directory):
    return glob.glob(os.path.join(glob.escape(str(directory)), 'claude-resume-*', '.credentials.json'))


def _read(path):
    try:
        with open(path, encoding='utf-8') as stream:
            value = json.load(stream)
        oauth = value.get('claudeAiOauth')
        return (value, oauth) if isinstance(oauth, dict) and oauth.get('accessToken') else (None, None)
    except (OSError, ValueError, AttributeError):
        return None, None


def _write(path, value):
    """原子替换。会话目录可能正被清理：目录没了就放弃，不重新创建。"""
    temp = '%s.%s' % (path, secrets.token_hex(6))
    fd = os.open(temp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        with os.fdopen(fd, 'w', encoding='utf-8') as stream:
            json.dump(value, stream)
        os.replace(temp, path)
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise


def _live():
    with _LOCK:
        for process in [p for p in _WATCHED if p.poll() is not None]:
            _WATCHED.pop(process)
        return list(_WATCHED.values())


def sync(directories, oauth):
    """把较新的令牌写进这些目录下的副本，返回更新的份数。"""
    if not oauth:
        return 0
    fresh = {key: value for key, value in oauth.items() if key != 'refreshToken'}
    changed = 0
    for directory in directories:
        for path in _copies(directory):
            value, current = _read(path)
            if (current is None or current['accessToken'] == fresh.get('accessToken')
                    or float(current.get('expiresAt') or 0) > float(fresh.get('expiresAt') or 0)):
                continue
            try:
                _write(path, {**value, 'claudeAiOauth': fresh})
                changed += 1
            except OSError:
                continue
    return changed


def sync_live(read=claude_auth.keychain_oauth):
    directories = [row[0] for row in _live()]
    if not any(_copies(directory) for directory in directories):
        return 0
    changed = sync(directories, read())
    if changed:
        _log('已为 %d 个运行中的 Claude 会话换上新的登录令牌' % changed)
    return changed


def refresh(binary, env, ensure=claude_auth.ensure_fresh_subscription, read=claude_auth.keychain_oauth):
    """续期并同步。续期要等一次模型请求结束，新令牌却早已写进钥匙串，所以边等边同步。"""
    result = ['failed']

    def run():
        try:
            result[0] = ensure(binary, env=env)
        except Exception:
            pass
    worker = threading.Thread(target=run, daemon=True)
    worker.start()
    worker.join(_REFRESH_POLL_S)
    while worker.is_alive():
        sync_live(read)
        worker.join(_REFRESH_POLL_S)
    if result[0] != 'skipped':
        sync_live(read)
    return result[0]


def _wait_seconds(rows, now):
    """距离最早一份副本进入续期窗口还有多久；没有副本时返回 None。"""
    expires = [float(current.get('expiresAt') or 0) / 1000 for directory, _, _ in rows
               for path in _copies(directory) for current in [_read(path)[1]] if current]
    return min(expires) - claude_auth.REFRESH_WINDOW_S - now if expires else None


def _run():
    global _thread
    while True:
        rows = _live()
        if not rows:
            with _LOCK:
                if not _WATCHED:
                    _thread = None
                    return
            continue
        try:
            wait = _wait_seconds(rows, time.time())
            if wait is not None and wait <= 0:
                refresh(rows[-1][1], rows[-1][2])
                wait = None
        except Exception as exc:
            _log('同步 Claude 登录令牌失败：%s' % type(exc).__name__)
            wait = None
        time.sleep(_POLL_S if wait is None else min(_POLL_S, max(.5, wait)))


def watch(process, directory, binary, env):
    """登记一个使用钥匙串登录副本的 Claude 进程；进程退出后自动移除。"""
    global _thread
    with _LOCK:
        _WATCHED[process] = (str(directory), binary, dict(env))
        if _thread is None:
            _thread = threading.Thread(target=_run, daemon=True, name='claude-credential-sync')
            _thread.start()
