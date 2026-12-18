"""Minimal child environment. Sidecars and probes never inherit turn capabilities."""
_BASE = frozenset('HOME PATH TMPDIR TMP TEMP USER LOGNAME LANG LC_ALL LC_CTYPE'.split())
TURN_CONTEXT_KEYS = frozenset((
    'CAROLINE_SESSION_ID', 'CAROLINE_ENGINE', 'CAROLINE_PUBLIC_ENGINE',
    'CAROLINE_UI_PORT', 'CAROLINE_UI_URL', 'CAROLINE_ROLE', 'CAROLINE_REPO_ROOT',
    'CAROLINE_DATA_HOME', 'CAROLINE_MEMORY_ROOT', 'CAROLINE_PROMPT_LOCALE',
    'CAROLINE_RECAP_REQUEST_PATH', 'CAROLINE_TEMPORARY_ASSISTANT',
    'CAROLINE_APP_CONTROL_SESSION_CAPABILITY', 'CAROLINE_APP_CONTROL_SOCKET',
    'CAROLINE_APP_CONTROL_CLI',
))


def child_env(env, *, turn=False):
    allowed = _BASE | TURN_CONTEXT_KEYS if turn else _BASE
    return {key: value for key, value in env.items() if key.upper() in allowed}
