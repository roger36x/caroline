"""One-way import of Caroline's two legacy API configurations, never CLI logins.

No credentials in the migration report or request body. A missing model produces
an inert connection; a custom endpoint requires local review and an exact match.
"""
from pathlib import Path
import hmac
import secrets
import re
import sqlite3

import credstore
from model_registry import (ConflictError, RegistryError, SERVICE_TEMPLATES,
                            default_registry, validate_endpoint_url)


# Only the old settings panel's own slots. Not OAuth, CLI homes, Pi extensions,
# arbitrary environment variables, or provider settings inside a conversation.
_PREVIEW_KEY = secrets.token_bytes(32)
_SOURCES = {
    'codex': ('openai', 'OPENAI_API_KEY', 'OPENAI_BASE_URL', 'OPENAI_MODEL', 'responses'),
    'claude': ('anthropic', 'ANTHROPIC_API_KEY', 'ANTHROPIC_BASE_URL', 'ANTHROPIC_MODEL', 'anthropic_messages'),
}
_MODEL = {'codex': re.compile(r'(?:gpt-|o[1-9]|codex-)[a-z0-9.-]{0,100}'),
          'claude': re.compile(r'claude-[a-z0-9.-]{1,100}')}


def _read():
    path = Path(credstore.SECRETS_PATH)
    if path.is_symlink() or path.parent.is_symlink() or (path.exists() and not path.is_file()):
        raise RegistryError('旧凭证文件类型不受支持')
    duplicates = set()
    values = credstore._secrets_read(duplicates=duplicates)
    return values, duplicates


def _inspect(source, values, duplicates):
    service, key, endpoint, _, _ = _SOURCES[source]
    value, url = values.get(key, ''), values.get(endpoint, '')
    token = source == 'claude' and values.get('ANTHROPIC_AUTH_TOKEN')
    if not value and not url and not token:
        return None
    default = SERVICE_TEMPLATES[service]['default_base_url']
    official = not url or url in (default, default + '/')
    row = {'source': source, 'service': service if official else 'custom', 'state': 'manual'}
    if not value or token or duplicates.intersection(credstore._NATIVE_KEYS[source]):
        return row
    if credstore.split_native_source(source, values):
        return row
    # Ignore placeholders, shell fragments, malformed values, and obvious
    # subscription credentials even if assigned to an API field by mistake.
    if (not re.fullmatch(r'[a-zA-Z0-9_.+~/=-]{12,1024}', value)
            or value.startswith(('sk-ant-oat', 'eyJ', 'REPLACE_', 'YOUR_'))):
        return row
    if official:
        # Bare environment names are also used for third-party proxies. Do
        # not assume the official recipient unless the key family matches.
        matches = (value.startswith('sk-ant-api') if source == 'claude' else
                   value.startswith(('sk-proj-', 'sk-svcacct-')) or bool(re.fullmatch(r'sk-[A-Za-z0-9]{48}', value)))
        other = 'claude' if source == 'codex' else 'codex'
        if matches and value != values.get(_SOURCES[other][1]):
            row['state'] = 'automatic'
        return row
    try:
        canonical = validate_endpoint_url(url, service_id='custom')
    except (ValueError, RegistryError):
        return row
    if url in (canonical, canonical + '/') and canonical.startswith('https://'):
        row['state'] = 'review'
        # Opaque per-boot revision, not an unkeyed fingerprint of the credential.
        # Never write the preview to the registry, operation receipts or logs.
        row['preview'] = hmac.digest(_PREVIEW_KEY,
            '\0'.join((source, url, value)).encode(), 'sha256').hex()
    return row


def _models(source, values, duplicates, options):
    name = _SOURCES[source][3]
    opts = options.get(source) if isinstance(options, dict) else None
    model = values.get(name) or (opts.get('model') if isinstance(opts, dict) else None)
    if (name in duplicates or not isinstance(model, str) or not _MODEL[source].fullmatch(model)
            or any(model == values.get(n) for n in credstore._LAUNCH_KEYS)):
        return []
    return [model]


def _create(registry, source, values, models, *, custom=False, alias=None, engines=None, protocol=None):
    service, key, endpoint, _, native_protocol = _SOURCES[source]
    # Freeze grants for unattended imports. New dispatch capabilities need
    # explicit opt-in; a template change must not widen an old key's scope.
    legacy_grants = {'codex': ('codex', 'pi', 'freehand'), 'claude': ('pi', 'freehand')}
    return registry.create_connection(
        alias=alias,
        service_id='custom' if custom else service, base_url=values.get(endpoint) or None,
        secret=values[key], protocol=protocol or native_protocol, models=models,
        engines=engines if custom else legacy_grants[source], _native_source=source)


def migrate(data_home, options, log):
    """Run before the first HTTP request. Keep native execution independent on failure."""
    report = []
    try:
        values, duplicates = _read()
        candidates = [row for s in _SOURCES if (row := _inspect(s, values, duplicates))]
        if not candidates:
            return []
        registry = default_registry(data_home)
        done = registry.imported_sources()
    except (RegistryError, OSError, ValueError, sqlite3.Error) as exc:
        log('model-import', '无法检查旧 API 配置，未修改原文件：' + type(exc).__name__)
        return [{'state': 'failed'}]
    for row in candidates:
        source = row['source']
        if source in done:
            continue
        if row['state'] == 'automatic':
            try:
                _create(registry, source, values, _models(source, values, duplicates, options))
                continue
            except (RegistryError, OSError, ValueError, sqlite3.Error) as exc:
                code = getattr(exc, 'code', '')
                if code == 'already_imported':
                    continue
                row['state'] = 'existing' if code in ('duplicate_alias', 'already_managed') else 'failed'
                log('model-import', f'{source} 未导入：{type(exc).__name__}')
        row.pop('preview', None)
        report.append(row)
    return report


def review_gateways():
    """Refresh only when the local user opens the custom gateway form."""
    try:
        values, duplicates = _read()
    except (OSError, ValueError):
        raise RegistryError('无法核对旧网关，请检查原配置', status=503) from None
    return [row for source in _SOURCES if (row := _inspect(source, values, duplicates))
            and row['state'] == 'review']


def confirm_gateway(registry, body):
    """Never allow client-controlled redirects of a legacy credential."""
    source = body.get('source')
    if not isinstance(source, str) or source not in _SOURCES:
        raise RegistryError('未知原生配置')
    try:
        values, duplicates = _read()
    except (OSError, ValueError):
        raise RegistryError('原生配置无法读取，请保留原配置并核对') from None
    candidate = _inspect(source, values, duplicates)
    if not candidate or candidate['state'] != 'review':
        raise ConflictError('原生配置已变化或无法导入，请核对')
    preview = body.get('preview')
    if (not isinstance(preview, str) or not preview.isascii() or
            not hmac.compare_digest(candidate['preview'], preview)):
        raise ConflictError('原生配置已变化，请重新打开设置核对')
    address = values[_SOURCES[source][2]]
    if body.get('base_url') not in (address.rstrip('/'), address.rstrip('/') + '/'):
        raise ConflictError('地址与原网关不符，未导入')
    models, engines = body.get('models'), body.get('engines')
    if (not isinstance(models, list) or not models or not all(isinstance(m, str) and m.strip() for m in models)
            or not isinstance(engines, list) or not all(isinstance(e, str) for e in engines)
            or not isinstance(body.get('protocol'), str) or not body['protocol']):
        raise RegistryError('请核对模型、引擎和协议')
    if body.get('remote_allowed') or 'secret' in body:
        raise RegistryError('导入不接受新密钥或远程授权')
    return _create(registry, source, values, models, custom=True, alias=body.get('alias'),
                   protocol=body['protocol'], engines=engines)


def uses_native_home(data_home):
    return Path(data_home).resolve() == (Path.home()/'.local/share/caroline/data').resolve()


def startup(data_home, read_workbench, log):
    # Alternate workspaces, isolated test processes and preview servers must
    # never silently copy the desktop user's credentials into another registry.
    if not uses_native_home(data_home):
        return []
    state = read_workbench()
    return migrate(data_home, state.get('engine_opts') if isinstance(state, dict) else None, log)
