"""Google Antigravity is optional; login state stays in the official CLI."""
import os
import shlex
import shutil
import stat
import sys

from .base import EngineSpec


def profile_dir(data_dir):
    return os.path.join(data_dir, 'adapter', 'antigravity', 'agy')


def prepare_profile(profile):
    os.makedirs(profile, exist_ok=True, mode=0o700)
    import oscompat
    st = os.lstat(profile)
    if not stat.S_ISDIR(st.st_mode) or oscompat.loose_mode(st.st_mode):
        raise OSError('Antigravity 登录目录必须是本机私有目录')


def open_login(data_dir):
    if not SPEC.available():
        raise OSError('请先在 macOS 安装 Google 官方 Antigravity CLI')
    executable = shutil.which(SPEC.bin)
    profile = profile_dir(data_dir)
    prepare_profile(profile)
    # Start outside the active project; this entry is for account login only.
    # agy >= 1.5 only accepts --gemini-dir after `acp`; `acp --login` signs in, then exits.
    cmd = 'cd ~ && ' + shlex.join([executable, 'acp', '--login', '--gemini-dir', profile])
    escaped = cmd.replace('\\', '\\\\').replace('"', '\\"').replace('\r', '\\r').replace('\n', '\\n')
    import oscompat
    oscompat.open_system_terminal(escaped)


class AntigravitySpec(EngineSpec):
    key = 'antigravity'
    bin = 'agy'
    display = 'Antigravity'
    icon = 'terminal'
    accent = 'rgba(112, 154, 237, .75)'
    desc = 'Google 账号登录 · 官方 Antigravity CLI（预览）'

    def available(self):
        return sys.platform == 'darwin' and bool(shutil.which(self.bin))

    def credentials(self):
        # A CLI binary is not evidence of login or subscription entitlement.
        return {'installed': self.available(), 'unknown': True, 'supported': sys.platform == 'darwin'}


SPEC = AntigravitySpec()
