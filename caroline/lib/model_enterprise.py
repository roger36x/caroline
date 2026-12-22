"""Local enterprise routes. Never create an API key record or import native credentials."""
from contextlib import contextmanager
import hashlib
import json
import os
from pathlib import Path
import secrets
import selectors
import shutil
import subprocess
import time

from model_registry import ConflictError, ForbiddenError, RegistryError
from model_services import ClaudeDispatch, CodexDispatch, Route, Selection, SelectionConflict


_PROTOCOL = {'claude': 'anthropic_messages', 'codex': 'responses'}


def _id(*fields):
    return hashlib.sha256(json.dumps(fields, sort_keys=True).encode()).hexdigest()[:32]


def _routes(engine):
    from settings import enterprise_catalog
    if engine not in _PROTOCOL:
        return
    for service in enterprise_catalog(engine, _include_entries=True):
        if service['status'] not in ('cached', 'on_request', 'ready'):
            continue
        provider = service['provider']
        for entry in service['entries']:
            model = entry['id']
            window = entry.get('context_window')
            if (type(window) is not int or window <= 0 or 'text' not in (entry.get('input') or [])
                    or len(model) > 1024 or not model.isprintable()):
                continue
            spec = dict(provider=provider, key=model, window=window, input=entry['input'],
                        levels=entry.get('thinking_levels') or ['off'])
            # The provider's opaque ID never becomes a CLI argument or a menu label.
            route = dict(route_id='ent_' + _id(engine, provider, model),
                         route_epoch=int(_id(spec)[:12], 16) + 1,
                         connection_id='ent_' + _id(provider), service_id=provider,
                         engine=engine, alias=service['name'], billing='enterprise',
                         model=str(entry.get('name') or model.split('/', 1)[1])[:200],
                         protocol=_PROTOCOL[engine], remote_allowed=False, verified=False)
            yield route, spec


def public_routes(engine):
    return [r for r, _ in _routes(engine)]


def resolve(route_id, epoch, engine, remote):
    if remote:
        raise ForbiddenError('企业授权模型仅限本机使用')
    for route, spec in _routes(engine):
        if route['route_id'] == route_id and route['route_epoch'] == epoch:
            return route, spec
    raise ConflictError('企业模型或权限已变化，请在本机刷新企业模型目录并重新选择')


def build_dispatch(sid, binding_id, engine, saved, allow_tools):
    try:
        route, spec = resolve(saved.get('route_id'), saved.get('route_epoch'), engine, False)
    except RegistryError as exc:
        raise SelectionConflict(str(exc)) from exc
    if any(saved.get(k) != route[k] for k in ('connection_id', 'service_id', 'protocol', 'model')):
        raise SelectionConflict('企业模型选择不匹配，请重新选择')
    # Use a neutral name to prevent CLI-specific parsing of aliases or effort suffixes.
    wire = Route(route['route_id'], route['connection_id'], route['alias'],
                 'enterprise-' + route['route_id'][4:], route['route_epoch'],
                 engine, route['protocol'], 'enterprise')
    selection = Selection(sid, binding_id, 1, wire)
    store = _BridgeStore(route, spec, allow_tools)
    if engine == 'claude':
        return _Claude(selection, store, route['service_id'])
    return _Codex(selection, store)


class _Enterprise:
    @property
    def enterprise_window(self):
        return self._store.spec['window']

    @property
    def enterprise_key(self):
        """The provider/model name Pi records, so usage groups by model across engines."""
        return self._store.spec['key']

    @property
    def enterprise_label(self):
        return self._store.route['service_id'], self._store.route['model']

    def open_bridge(self, directory, effort, cancelled):
        return self._store.open(self.selection, directory, effort, cancelled)


class _Claude(_Enterprise, ClaudeDispatch):
    pass


class _Codex(_Enterprise, CodexDispatch):
    pass


def _extension(provider):
    from pi_extensions import (ENTERPRISE_PROVIDERS, LOCAL_ENTERPRISE_PROVIDERS,
                               local_provider_dir, enterprise_providers)
    if provider in enterprise_providers():
        if provider in LOCAL_ENTERPRISE_PROVIDERS:
            return local_provider_dir() / LOCAL_ENTERPRISE_PROVIDERS[provider][0]
        if provider in ENTERPRISE_PROVIDERS:
            return Path(__file__).parent / 'engine_adapters' / 'pi_providers.ts'
    raise SelectionConflict('企业扩展已变化，请检查本机授权')


class _BridgeStore:
    """Authority for one model and one native invocation, owned by ExecutionScratch."""
    def __init__(self, route, spec, allow_tools):
        self.route, self.spec, self.allow_tools = route, spec, allow_tools
        self._endpoint = self._access = self._process = None

    def check(self, selection):
        route = selection.route
        try:
            current, _ = resolve(route.route_id, route.route_epoch, route.engine, False)
        except RegistryError as exc:
            raise SelectionConflict(str(exc)) from exc
        if current != self.route or (self._process and self._process.poll() is not None):
            raise SelectionConflict('企业模型目录已改变或转接已停止')
        return self._endpoint

    def check_history(self, selection, state):
        self.check(selection)  # Same local selection/consent fence as API routes.

    def resolve_credentials(self, selection):
        endpoint = self.check(selection)
        if not endpoint or not self._access:
            raise SelectionConflict('企业模型转接尚未就绪')
        return endpoint, self._access

    @contextmanager
    def open(self, selection, directory, effort, cancelled):
        from shepherd.host_env import child_env
        from shepherd.pi_connector import pi_sdk_root
        from shepherd.freehand_pi import _NETWORK
        self.check(selection)
        root, node = pi_sdk_root(), shutil.which('node')
        if not root or not node:
            raise SelectionConflict('企业模型需要本机 Pi SDK 和 Node')
        extension = _extension(self.spec['provider'])
        folder = directory / 'enterprise-pi'
        folder.mkdir(mode=0o700)
        env = child_env(os.environ)
        env.update({k:v for k,v in os.environ.items() if k.upper() in _NETWORK})
        env.update(PI_CODING_AGENT_DIR=str(folder), PI_OFFLINE='1', PI_SKIP_VERSION_CHECK='1')
        script = Path(__file__).resolve().parent / 'shepherd' / 'enterprise_bridge.mjs'
        config = dict(self.spec, engine=selection.route.engine, model=selection.route.model,
                      sessionId=_id(selection.binding_id, selection.route.route_id),
                      effort=effort, allowTools=self.allow_tools, access=secrets.token_hex(32))
        # No project extensions, personal Pi profiles, transcript or CLI secret arguments.
        with subprocess.Popen([node, str(script), root, '--provider', self.spec['provider'],
                               '--extension', str(extension)], cwd=folder, env=env,
                              stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                              stderr=subprocess.DEVNULL) as proc:
            self._process = proc
            try:
                proc.stdin.write(json.dumps(config).encode() + b'\n')
                proc.stdin.flush()
                deadline = time.monotonic() + 25
                reply = b''
                with selectors.DefaultSelector() as poll:
                    poll.register(proc.stdout, selectors.EVENT_READ)
                    while not cancelled.is_set() and time.monotonic() < deadline and len(reply) < 256:
                        if not poll.select(.15):
                            continue
                        data = os.read(proc.stdout.fileno(), 256)
                        if not data:
                            break
                        reply += data
                        if b'\n' in reply:
                            break
                if cancelled.is_set():
                    raise SelectionConflict('企业模型启动已取消')
                port = int(reply) if reply.endswith(b'\n') and reply[:-1].isdigit() and len(reply) <= 6 else 0
                if not 0 < port <= 65535:
                    raise SelectionConflict('企业模型未就绪，请检查本机登录、网络和所选模型的访问权限')
                self._endpoint = f'http://127.0.0.1:{port}/v1'
                self._access = config.pop('access')
                self.check(selection)
                yield
            finally:
                self._endpoint = self._access = None
                proc.terminate()
                try:
                    proc.wait(timeout=2)
                except subprocess.TimeoutExpired:
                    proc.kill()
