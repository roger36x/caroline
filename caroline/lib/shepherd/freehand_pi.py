"""Pi model transport only. No Pi agent session, tool executor or transcript."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import time


_NETWORK = frozenset(('HTTP_PROXY', 'HTTPS_PROXY', 'ALL_PROXY', 'NO_PROXY', 'CAROLINE_NETWORK_MODE',
                      'NODE_EXTRA_CA_CERTS', 'SSL_CERT_FILE', 'SSL_CERT_DIR', 'PI_CODING_AGENT_DIR',
                      'XDG_CONFIG_HOME', 'XDG_DATA_HOME', 'XDG_CACHE_HOME'))


def bridge_env(env, source, data):
    if data.get('pi'):
        # Move network settings out of the Freehand process environment before Agent starts.
        env.update({'FH_PI_' + k: v for k, v in source.items() if k.upper() in _NETWORK})
    return env


def fingerprint(spec):
    files = [Path(spec['dir']) / 'models.json', *map(Path, spec['extensions'])]
    stamps = []
    for path in files:
        try:
            st = path.stat()
            stamps.append([st.st_ino, st.st_size, st.st_mtime_ns])
        except FileNotFoundError:
            stamps.append(None)
    return hashlib.sha256(json.dumps([spec, stamps], sort_keys=True).encode()).hexdigest()


def resolve(entry):
    from pi_extensions import provider_extension_args
    from .pi_connector import pi_sdk_root
    from .store import Conflict
    root, node = pi_sdk_root(), shutil.which('node')
    if not root or not node:
        raise Conflict('Freehand 使用 Pi 模型需要本机 Pi SDK 和 Node')
    folder = os.environ.get('PI_CODING_AGENT_DIR') or '~/.pi/agent'
    spec = {'sdk': root, 'node': node, 'dir': str(Path(folder).expanduser().resolve()),
            'extensions': provider_extension_args()[1::2], 'provider': entry['provider'],
            'model': entry['id'][3:], 'window': entry['contextWindow'], 'input': entry['input']}
    return fingerprint(spec), spec


def managed_spec(dispatch, directory):
    """Use a new Pi directory per call, not the global provider catalog."""
    from .pi_connector import pi_sdk_root
    from .store import Conflict
    root, node = pi_sdk_root(), shutil.which('node')
    if not root or not node:
        raise Conflict('受管 Freehand 需要本机 Pi SDK 和 Node')
    folder = directory / 'managed-pi'
    folder.mkdir(mode=0o700)
    dispatch.configure(folder)
    return {'sdk': root, 'node': node, 'dir': str(folder), 'extensions': [],
            'provider': dispatch.provider, 'model': dispatch.model_ref,
            'window': 128000, 'input': ['text'], 'managed': True}


class Transport:
    def __init__(self, data):
        spec = data['pi']
        self.proc = None
        self.ready = False
        self.error = None
        if data['model'] != 'pi/' + spec['model'] or data['route'] != fingerprint(spec):
            return
        env = {k: v for k, v in os.environ.items() if k in (
            'HOME', 'PATH', 'USER', 'LOGNAME', 'LANG', 'LC_ALL', 'LC_CTYPE', 'TMPDIR', 'TEMP', 'TMP',
            'SYSTEMROOT', 'USERPROFILE', 'APPDATA', 'LOCALAPPDATA')}
        for key in list(os.environ):
            if key.startswith('FH_PI_') and key[6:].upper() in _NETWORK:
                env[key[6:]] = os.environ.pop(key)
        env.update(PI_OFFLINE='1', PI_SKIP_VERSION_CHECK='1', PI_CODING_AGENT_DIR=spec['dir'])
        if spec.get('managed'):
            # The private first frame arrives before readiness; it is never
            # serialized in bootstrap, transcript, CLI arguments or the tool env.
            import sys
            auth = json.loads(sys.stdin.readline())
            if auth.get('type') != 'provider_auth' or not auth.get('value') or spec['extensions']:
                return
            env.update(HOME=spec['dir'], CFFIXED_USER_HOME=spec['dir'], USERPROFILE=spec['dir'],
                       CAROLINE_MODEL_ACCESS=auth.pop('value'))
        args = [spec['node'], str(Path(__file__).with_suffix('.mjs')), spec['sdk'],
                '--provider', spec['provider'], '--model', spec['model']]
        for extension in spec['extensions']:
            args += ['--extension', extension]
        self.proc = subprocess.Popen(args, env=env, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                     stderr=subprocess.DEVNULL, text=True, encoding='utf-8')
        try:
            self.send({'effort': data['effort'], 'window': spec['window'], 'input': spec['input'],
                       'sessionId': data['pi_session_id']})
            reply = self.read()
            self.ready = (reply.get('type') == 'ready' and reply.get('model') == spec['model']
                          and data['route'] == fingerprint(spec))
            self.error = reply.get('reason')
        except BaseException:
            self.close()
            raise

    def send(self, obj):
        self.proc.stdin.write(json.dumps(obj, allow_nan=False) + '\n')
        self.proc.stdin.flush()

    def read(self):
        line = self.proc.stdout.readline()
        if not line:
            raise RuntimeError('Pi transport closed')
        return json.loads(line)

    def stop(self):
        if self.proc and self.proc.poll() is None:
            self.proc.terminate()

    def close(self):
        if not self.proc:
            return
        self.stop()
        try:
            self.proc.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        self.proc.stdin.close()
        self.proc.stdout.close()

    def attach(self, agent):
        from freehand.runtime.agent import ModelError

        def call_model():
            agent._check_cancel()
            req = agent._summary_request or agent
            started = time.monotonic()
            try:
                self.send({'system': req.prompt, 'items': req.items, 'tools': req.tools,
                           'limit': req.cfg.get('max_output_tokens')})
                while True:
                    frame = self.read()
                    agent._check_cancel()
                    if frame['type'] == 'delta':
                        if not agent._summary_request:
                            agent.observe('stream', event='response.output_text.delta', data={'delta': frame['text']})
                    elif frame['type'] == 'thinking':
                        if not agent._summary_request:
                            agent.observe('stream', event='response.reasoning_summary_text.delta',
                                          data={'delta': frame['text']})
                    elif frame['type'] == 'response':
                        return {**frame['response'], '_latency_s': time.monotonic() - started}
                    elif frame['type'] == 'error':
                        self.error = frame.get('reason')
                        if self.error == 'context':
                            raise ModelError(400, 'context_length_exceeded')
                        raise ModelError(400, 'Pi model request failed')
                    else:
                        raise RuntimeError('Unexpected Pi frame')
            except Exception:
                agent._check_cancel()
                raise
        agent.call_model = call_model
