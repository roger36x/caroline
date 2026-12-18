"""Experimental same-document filter summaries; never a substitute for write approval."""
import json
import re


def valid_request(spec, value, expected, key):
    if not isinstance(spec, dict) or set(spec) - {'scope', 'max_nodes'}:
        return False
    scope = spec.get('scope')
    limit = spec.get('max_nodes', 24)
    condition = value.get('wait_for')
    return bool(isinstance(key, str) and key.strip() and isinstance(scope, str) and re.fullmatch(r'#[a-zA-Z][a-zA-Z0-9_-]{0,63}', scope)
                and type(limit) is int and 1 <= limit <= 40
                and isinstance(expected, str) and re.fullmatch(r'\d+:\d+', expected)
                and isinstance(value.get('node_id'), str)
                and re.fullmatch(expected.split(':')[0] + r':n\d+', value['node_id'])
                and set(value) == {'node_id', 'value', 'wait_for'} and isinstance(value['value'], str)
                and isinstance(condition, dict) and set(condition) <= {'selector', 'state', 'timeout_ms'}
                and condition.get('selector') == scope and condition.get('state') == 'visible')


def version_matches(version, previous):
    if not isinstance(version, str) or not re.fullmatch(r'[0-9]{1,16}:[0-9]{1,16}', version):
        return False
    epoch, revision = version.split(':')
    return (bool(re.fullmatch(r'[0-9]{1,16}:[0-9]{1,16}', previous))
            and epoch == previous.split(':')[0] and int(revision) >= int(previous.split(':')[1]))


def project(raw, spec, row, version):
    """Do not trust echoed fields or return arbitrary adapter payloads."""
    if not version_matches(version, row['after_version']):
        return None, 'context_changed'
    if not isinstance(raw, dict):
        return None, 'observation_missing'
    error = raw.get('error')
    if error in ('scope_unsafe', 'scope_changed', 'scope_empty', 'scope_truncated', 'context_changed'):
        return None, error
    if (not isinstance(version, str) or not re.fullmatch(r'\d+:\d+', version)
            or version.split(':')[0] != row['expected_version'].split(':')[0]
            or raw.get('observation_version') != version or raw.get('resource_id') != row['resource_id']
            or raw.get('scope') != spec['scope'] or raw.get('truncated') is not False):
        return None, 'observation_mismatch'
    buttons = raw.get('buttons')
    if not isinstance(buttons, list) or not 1 <= len(buttons) <= spec.get('max_nodes', 24):
        return None, 'scope_truncated'
    result = {'scope': spec['scope'], 'observation_version': version, 'buttons': [], 'truncated': False}
    for button in buttons:
        if (not isinstance(button, dict) or not isinstance(button.get('name'), str)
                or not 1 <= len(button['name']) <= 120 or type(button.get('disabled')) is not bool):
            return None, 'scope_unsafe'
        result['buttons'].append({'name': button['name'], 'disabled': button['disabled']})
    if len(json.dumps(result, ensure_ascii=False).encode('utf-8', 'replace')) > 8192:
        return None, 'scope_truncated'
    return result, ''
