"""Antigravity tool calls as the tool cards every engine shares.

agy reports its own tool names (`read_file`, `run_command`) and capitalised
argument keys (`Path`, `CommandLine`, `toolSummary`). The chat UI recognises one
vocabulary: read / write / edit / bash / grep / glob / list / webfetch /
websearch / todowrite / subagent, with `file_path`, `command`, `description`,
`pattern`, `url`. This module translates for display only. The archived ACP
frames and the public ledger keep the native form; their hashes are committed.
"""

_PATH = ('path', 'file', 'filepath', 'absolutepath', 'targetfile', 'filename')
_DIRECTORY = ('searchpath', 'searchdirectory', 'directorypath', 'directory', 'path', 'cwd')
_SUMMARY = ('toolsummary', 'description', 'explanation', 'taskname')
_QUERY = ('query', 'pattern', 'searchquery', 'searchterm', 'regex')
_TODO_STATUS = {'done': 'completed', 'completed': 'completed', 'in_progress': 'in_progress',
                'pending': 'pending', 'cancelled': 'completed'}


def _first(raw, names):
    for name in names:
        value = raw.get(name)
        if isinstance(value, str) and value.strip():
            return value
    return ''


def _scalars(raw, cap):
    return {str(key)[:40]: (value[:cap] if isinstance(value, str) else value)
            for key, value in list(raw.items())[:16]
            if isinstance(value, (str, int, float, bool))}


def _todos(steps, cap):
    rows = []
    for step in steps[:64]:
        if not isinstance(step, dict):
            continue
        title = step.get('title') if isinstance(step.get('title'), str) else step.get('content')
        if isinstance(title, str) and title.strip():
            rows.append({'content': title[:min(cap, 500)],
                         'status': _TODO_STATUS.get(str(step.get('status')), 'pending')})
    return rows


def tool_view(name, kind, raw, cap=20000):
    """→ (tool, input, described). `described` is False when agy's own title is
    still the best one-line summary the card has."""
    native = raw if isinstance(raw, dict) else {}
    low = {str(key).lower(): value for key, value in native.items()}
    label = str(name or kind or 'tool')
    ident = label.lower()
    kind = str(kind or '').lower()
    clip = lambda text: text[:cap]
    summary = _first(low, _SUMMARY)

    steps = low.get('steps') if isinstance(low.get('steps'), list) else low.get('todos')
    if isinstance(steps, list) and ('step' in ident or 'todo' in ident or 'plan' in ident):
        return 'todowrite', {'todos': _todos(steps, cap)}, True

    if 'subagent' in ident or ident in ('task', 'agent'):
        task = _first(low, ('prompt', 'task', 'instructions', 'message'))
        view = {key: clip(value) for key, value in (('description', summary), ('prompt', task)) if value}
        return ('subagent', view, True) if view else ('subagent', _scalars(native, cap), False)

    if kind == 'execute':
        command = _first(low, ('commandline', 'command', 'cmd'))
        if command:
            view = {'command': clip(command)}
            if summary:
                view['description'] = clip(summary)
            if _first(low, ('cwd',)):
                view['cwd'] = clip(low['cwd'])
            return 'bash', view, True
        return 'bash', _scalars(native, cap), False

    if kind in ('read', 'edit', 'delete', 'move'):
        path = _first(low, _PATH)
        tool = {'read': 'read', 'delete': label.replace('_', ' '), 'move': label.replace('_', ' ')}.get(
            kind, 'write' if ('write' in ident or 'create' in ident) else 'edit')
        if path:
            view = {'file_path': clip(path)}
            for source, target in (('content', 'content'), ('codecontent', 'content'),
                                   ('targetcontent', 'old_string'), ('replacementcontent', 'new_string')):
                if isinstance(low.get(source), str) and target not in view:
                    view[target] = clip(low[source])
            return tool, view, True
        return tool, _scalars(native, cap), False

    if kind == 'search':
        tool = ('glob' if ('find' in ident or 'glob' in ident)
                else 'list' if ('list' in ident or 'dir' in ident) else 'grep')
        query, where = _first(low, _QUERY), _first(low, _DIRECTORY)
        view = {key: clip(value) for key, value in (('pattern', query), ('path', where)) if value}
        return (tool, view, True) if view else (tool, _scalars(native, cap), False)

    if kind == 'fetch':
        url, query = _first(low, ('url', 'uri', 'link')), _first(low, _QUERY)
        if query and (not url or 'search' in ident):
            return 'websearch', {'query': clip(query)}, True
        if url:
            return 'webfetch', {'url': clip(url)}, True
        return 'webfetch', _scalars(native, cap), False

    # Tools the shared cards have no shape for (schedule, manage_task, …): keep
    # every argument visible and add the one line that says what the step is for.
    view = _scalars(native, cap)
    described = summary or _first(low, ('prompt',))
    if not described and isinstance(low.get('action'), str):
        target = str(low.get('taskid') or low.get('id') or '').rsplit('/', 1)[-1]
        described = (low['action'] + ' ' + target).strip()
    if described:
        view['description'] = clip(described)
    return label.replace('_', ' '), view, bool(described)
