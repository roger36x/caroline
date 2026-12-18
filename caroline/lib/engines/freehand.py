"""Freehand is an optional external Python installation, not a backend dependency."""
import json
import os
from pathlib import Path
import shutil
import subprocess
import threading
import time

from .base import EngineSpec

HOST = Path(__file__).resolve().parents[1] / 'shepherd' / 'freehand_host.py'
_lock = threading.Lock()
_cache = {}


def host_command(binary=None):
    entry = binary or shutil.which('freehand')
    if not entry:
        raise FileNotFoundError('freehand')
    # Do not resolve the venv's Python symlink: doing so loses its site-packages.
    folder = Path(entry).resolve().parent
    python = folder / ('python.exe' if os.name == 'nt' else 'python')
    if not python.is_file():
        raise FileNotFoundError('Freehand requires its own Python environment')
    return [str(python), '-I', '-B', str(HOST)]


def host_env(env, *, turn=False):
    from shepherd.host_env import child_env
    result = child_env(env, turn=turn)
    for key in ('FREEHAND_HOME', 'SYSTEMROOT', 'USERPROFILE', 'LOCALAPPDATA', 'APPDATA'):
        if key in env:
            result[key] = env[key]
    return result


def catalog(*, refresh=False):
    env = host_env(os.environ)
    with _lock:
        try:
            command = host_command()
            key = (command[0], env.get('HOME'), env.get('FREEHAND_HOME'))
            if not refresh and _cache.get('key') == key and _cache['until'] > time.monotonic():
                return _cache['value']
            proc = subprocess.run(command + ['--probe'], env=env, stdin=subprocess.DEVNULL,
                                  stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, timeout=5)
            result = json.loads(proc.stdout)
            if proc.returncode or result.get('type') != 'catalog' or not result.get('models'):
                return {}
            _cache.update(key=key, value=result, until=time.monotonic()+30)
            return result
        except (OSError, ValueError, subprocess.TimeoutExpired):
            return {}


class FreehandSpec(EngineSpec):
    key = bin = 'freehand'
    display = 'Freehand'
    icon = 'terminal'
    accent = 'rgba(45, 146, 125, .8)'
    desc = 'Freehand · Python'

    def available(self):
        return bool(shutil.which(self.bin))

    def credentials(self):
        state = catalog()
        return {'installed': self.available(), 'logged_in': state.get('ready') is True,
                'unknown': not bool(state), 'supported': True}


SPEC = FreehandSpec()
