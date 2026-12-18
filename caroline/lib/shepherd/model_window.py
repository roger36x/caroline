"""Short-lived, per-binding planning evidence. Never a checkpoint or a model default."""
import json
import logging
import time
from pathlib import Path

from .coordinator import digest
from .store import _replace_json

_LOG = logging.getLogger(__name__)
_TTL = {'claude': 86400, 'pi': 1800}


def _capacity(value):
    return value if type(value) is int and 0 < value <= 2**31 - 1 else 0


class ClaudeWindow:
    """Only the parent query's actual model can select a modelUsage row."""
    def __init__(self, session_id):
        self.session_id = session_id
        self.model = ''
        self.window = 0

    def observe(self, event):
        if (not isinstance(event, dict) or not self.session_id
                or event.get('session_id') != self.session_id or event.get('parent_tool_use_id')):
            return
        kind = event.get('type')
        if kind == 'assistant' and not event.get('isApiErrorMessage'):
            message = event.get('message')
            model = message.get('model') if isinstance(message, dict) else None
            if isinstance(model, str) and model and model != '<synthetic>':
                self.model = model
        elif kind == 'result':
            self.window = 0
            usage = event.get('modelUsage')
            if (self.model and event.get('subtype') == 'success' and not event.get('is_error')
                    and isinstance(usage, dict)):
                row = usage.get(self.model)
                if isinstance(row, dict):
                    self.window = _capacity(row.get('contextWindow'))


class WindowCache:
    """One replaceable observation per engine in this conversation's private archive."""
    def __init__(self, connector, opts, env):
        self.engine = connector.engine
        self.path = None
        model = opts.get('model')
        if self.engine not in _TTL or not model or model == 'default':
            return
        self.path = Path(connector.archive.directory) / ('window-' + self.engine + '.json')
        # No credentials, prompts, URLs or account identifiers in the file.
        names = (('ANTHROPIC_BASE_URL', 'ANTHROPIC_MODEL', 'ANTHROPIC_DEFAULT_OPUS_MODEL',
                  'ANTHROPIC_DEFAULT_SONNET_MODEL', 'ANTHROPIC_DEFAULT_HAIKU_MODEL',
                  'CLAUDE_CODE_USE_BEDROCK', 'CLAUDE_CODE_USE_VERTEX', 'CLAUDE_CODE_USE_FOUNDRY',
                  'CLAUDE_CONFIG_DIR', 'DESK_SHEPHERD_CLAUDE_BINARY')
                 if self.engine == 'claude' else ('PI_CODING_AGENT_DIR',))
        self.key = digest([1, connector.binding['binding_id'], self.engine, connector.native_cwd,
                           model, opts.get('provider') or '', [env.get(k, '') for k in names]])

    def resolve(self, advertised, configured):
        if advertised:
            return advertised, 'catalog'
        cached = self.load()
        if configured and (not cached or configured <= cached):
            return configured, 'configured'
        if cached:
            return cached, 'claude_usage' if self.engine == 'claude' else 'pi_catalog_cache'
        return 0, 'unknown'

    def load(self):
        if self.path is None:
            return 0
        try:
            with self.path.open(encoding='utf-8') as f:
                data = json.loads(f.read(1024))
            if (isinstance(data, dict) and data.get('key') == self.key
                    and type(data.get('at')) is int and 0 <= time.time() - data['at'] < _TTL[self.engine]):
                return _capacity(data.get('window'))
        except FileNotFoundError:
            pass
        except (OSError, ValueError, RecursionError) as exc:
            _LOG.warning('Invalid %s window cache: %s', self.engine, type(exc).__name__)
        return 0

    def save(self, window):
        if self.path is None or not _capacity(window):
            return
        try:
            _replace_json(self.path, {'key': self.key, 'window': window, 'at': int(time.time())})
        except OSError as exc:
            # The turn is already committed. A missing hint cannot uncommit it.
            _LOG.warning('Cannot save %s window cache: %s', self.engine, type(exc).__name__)
