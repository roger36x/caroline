"""Wake the conversations a planned restart interrupted, once, after it completes.

The backend, not a model, records who was interrupted: it lists live turns when the
restart is submitted and again when shutdown really begins. The next backend turns
the list into ordinary mailbox notices. A crash, a user stop or a plain quit leaves
no accepted record and wakes nobody.
"""
import json
import logging
import re
import threading
import time
import uuid

import peer_mailbox
from engine_adapters import interrupt_source
from peer_message import MODEL_HEAD, MODEL_HEAD_EN, MODEL_HEADS, TAIL, TAIL_EN, has_tail

LOG = logging.getLogger(__name__)
KEY = 'restart'            # mailbox row owned by the backend, never by a conversation
MAX_RESUMES = 2            # further interruptions of the same work need the user
MAX_NOTE = 1000
_STALE_ACCEPT, _STALE_WAKE = 120, 600
_SID = re.compile(r'adp_[a-zA-Z0-9_-]{1,150}')
_NOTICE = re.compile(r'notice_([1-9][0-9]{0,2})_[a-f0-9]{32}')   # hops since a person last spoke
# A hint for emphasis only. Every notice already says unknown outcomes need checking.
_RISKY = re.compile(
    r'\b(push|publish|release|deploy|rollback|sync-home|rm|rmdir|unlink|delete|drop|truncate|'
    r'send|submit|merge|migrate|kill|curl\s[^|]*-X\s*(POST|PUT|DELETE|PATCH))\b'
    r'|发布|部署|上线|推送|删除|发送|提交', re.I)
_LOCK = threading.RLock()


def _path(home):
    return peer_mailbox._root(home) / 'restart-resume.json'


def _load(home):
    try:
        value = json.loads(_path(home).read_text(encoding='utf-8'))
    except FileNotFoundError:
        return {}
    except (OSError, ValueError):
        LOG.exception('Restart resume record is unreadable; nobody will be woken from it')
        return {}
    return value if isinstance(value, dict) else {}


def _store(home, value):
    peer_mailbox._write(_path(home), value, durable=True)


def _excerpt(text, limit=160):
    text = str(text or '')
    if has_tail(text):
        for head in MODEL_HEADS:
            text = text.removeprefix(head)
        text = text.split(TAIL)[0].split(TAIL_EN)[0]
    text = ' '.join(text.split())
    return text[:limit] + ('…' if len(text) > limit else '')


def _title(ad, sid):
    row = ad.index.get(sid) or {}
    return ' '.join(str(row.get('assistant_child_name') or row.get('title') or sid).split())[:40]


def _operation(ctx):
    """The step still running when the turn was cut; its outcome is unknown."""
    parts = ctx.get('parts') or {}
    for pid in reversed(list(ctx.get('order') or ())):
        part = parts.get(pid) or {}
        state = part.get('state') or {}
        if part.get('type') != 'tool' or state.get('status') not in ('running', 'pending'):
            continue
        inputs = state.get('input') if isinstance(state.get('input'), dict) else {}
        # Never copy the command itself: it can be long or carry private values.
        return {'tool': str(part.get('tool') or 'tool')[:40],
                'desc': _excerpt(inputs.get('description') or state.get('title'), 100),
                'risky': bool(_RISKY.search(json.dumps(inputs, ensure_ascii=False)[:20000]))}
    return None


def _live_rows(adapters, chains, initiator):
    rows, children = {}, {}
    for ad in adapters:
        child_of = getattr(ad, 'agent_run_child', None)
        for sid, ctx in list(getattr(ad, '_live', {}).items()):
            if (sid in rows or not isinstance(ctx, dict) or not _SID.fullmatch(str(sid))
                    or sid not in ad.index or ctx.get('aside_turn')
                    or (ctx.get('aborted') and interrupt_source.by_user(ctx))
                    or ctx.get('peer_request_id')
                    or str(ctx.get('text') or '').strip() == '/compact'):
                continue
            marker = child_of(sid) if callable(child_of) else None
            if marker:  # One-shot: it cannot continue, so only its parent hears of it.
                parent = marker.get('parent')
                children[parent] = children.get(parent, 0) + 1
                continue
            rid = str(ctx.get('client_request_id') or '')
            depth = _NOTICE.fullmatch(rid)
            chain = chains.get(sid) or {}
            resumed = bool(rid) and chain.get('rid') == rid
            rows[sid] = {
                'seq': int(ctx.get('seq') or 0), 'title': _title(ad, sid),
                'locale': ad.session_locale(sid), 'depth': int(depth[1]) if depth else 1,
                'resumes': (int(chain.get('resumes') or 0) if resumed else 0) + 1,
                # Keep the user's request, not the wake-up text, across a second restart.
                'asked': chain.get('asked') if resumed else
                    _excerpt(ctx.get('_user_text') or ctx.get('text')),
                # Already stopping, but no person is known to have asked: let the user decide.
                'unexplained': bool(ctx.get('aborted')),
                'operation': _operation(ctx), 'interrupted': True}
    for parent, count in children.items():
        if parent in rows:
            rows[parent]['children'] = count
    if initiator in rows:
        rows[initiator]['initiator'] = True
    return rows


def arm(home, adapters, operation_id, boot_id, initiator='', note=''):
    """Record the live turns before the host is asked to stop this backend."""
    with _LOCK:
        value = _load(home)
        chains = value.get('chains') or {}
        rows = _live_rows(adapters, chains, initiator)
        value['record'] = {'operation_id': operation_id, 'boot_id': boot_id, 'at': time.time(),
                           'state': 'armed', 'initiator': initiator if initiator in rows else '',
                           'note': str(note or '').strip()[:MAX_NOTE] if initiator in rows else '',
                           'sessions': rows}
        _store(home, value)
        return len(rows)


def _discard(home, value):
    if value.pop('record', None) is not None:
        _store(home, value)


def disarm(home, operation_id):
    """The host refused: this backend keeps running and nothing was interrupted."""
    with _LOCK:
        value = _load(home)
        if (value.get('record') or {}).get('operation_id') == operation_id:
            _discard(home, value)


def accepted(home, operation_id):
    with _LOCK:
        value = _load(home)
        record = value.get('record') or {}
        if record.get('operation_id') == operation_id and record.get('state') == 'armed':
            record['state'] = 'accepted'
            _store(home, value)


def capture(home, adapters, operation_id):
    """Final list, taken at shutdown before any turn is aborted."""
    with _LOCK:
        value = _load(home)
        record = value.get('record')
        if not record:
            return
        if (not operation_id or record.get('operation_id') != operation_id
                or time.time() - record.get('at', 0) > _STALE_ACCEPT):
            _discard(home, value)  # An ordinary exit after an abandoned restart.
            return
        initiator = record.get('initiator') or ''
        before = (record.get('sessions') or {}).get(initiator)
        rows = _live_rows(adapters, value.get('chains') or {}, initiator)
        if before and initiator not in rows:
            # It may have ended its turn normally after submitting the restart and is
            # still owed the result, unless the user stopped it meanwhile.
            owner = next((ad for ad in adapters if initiator in ad.index), None)
            live = (getattr(owner, '_live', {}) or {}).get(initiator)
            stopped = bool(live and live.get('aborted')) or (
                owner is not None and not live and _outcome(owner, initiator, before['seq']) == 'stopped')
            if owner is not None and not stopped:
                rows[initiator] = {**before, 'interrupted': False, 'operation': None}
        record.update(sessions=rows, state='final')
        _store(home, value)


def _tail_infos(path, chunk=1 << 18):
    """Yield stored messages newest first without parsing a long conversation."""
    with open(path, 'rb') as stream:
        end = stream.seek(0, 2)
        rest = b''
        while end > 0:
            size = min(chunk, end)
            end -= size
            stream.seek(end)
            lines = (stream.read(size) + rest).split(b'\n')
            rest = lines.pop(0)
            for line in reversed(lines):
                if line.strip():
                    yield json.loads(line)
        if rest.strip():
            yield json.loads(rest)


def _outcome(ad, sid, seq):
    """'newer' user turn, 'done', 'stopped' (interrupted/failed) or '' for one stored turn."""
    try:
        for row in _tail_infos(ad._msg_path(sid)):
            info = row.get('info') or {}
            current = int(info.get('seq') or 0)
            if current > seq:
                text = next((p.get('text') for p in row.get('parts') or [] if p.get('type') == 'text'), '')
                # A notice from another conversation does not continue the interrupted work.
                if info.get('role') == 'user' and not has_tail(text):
                    return 'newer'
                continue
            if current == seq and info.get('role') == 'assistant':
                return 'stopped' if info.get('interrupted') or info.get('failed') else 'done'
            return ''
    except (OSError, ValueError, TypeError):
        LOG.warning('Unable to read the last stored turn of %s', sid)
    return ''


def superseded(ad, sid, row):
    """The user already moved on, or the turn finished before the backend stopped."""
    outcome = _outcome(ad, sid, int(row.get('seq') or 0))
    return outcome == 'newer' or (outcome == 'done' and row.get('interrupted', True))


def dispatched(home, sid, rid, row):
    """Remember which turn is a resumption, so repeated restarts cannot loop it."""
    with _LOCK:
        value = _load(home)
        value.setdefault('chains', {})[sid] = {
            'rid': rid, 'resumes': row.get('resumes', 1), 'asked': row.get('asked') or ''}
        _store(home, value)


def _text(sid, row, record, facts, held):
    en = row.get('locale') == 'en'
    operation = row.get('operation') or {}
    lines = []
    if row.get('initiator'):
        old, new = str(record.get('boot_id') or '')[:8], str(facts.get('boot_id') or '')[:8]
        lines.append(
            f'The backend restart you started has completed (boot {old} -> {new}). Do not restart again.'
            if en else f'你发起的后端重启已经完成（boot {old} → {new}）。不要再次重启。')
        if record.get('note'):
            lines.append(('The note you left for yourself: ' if en else '你重启前给自己留的说明：') + record['note'])
        others = [(key, item) for key, item in record['sessions'].items() if key != sid]
        for title, names in (
                ('Being woken automatically by Caroline, do not message them again: ' if en else
                 '由 Caroline 自动唤醒、不必重复留言的会话：', [
                     f"{item['title']} ({key})" for key, item in others if key not in held]),
                ('Waiting for the user to confirm: ' if en else '需用户确认后才继续的会话：', [
                     f"{item['title']} ({key})" for key, item in others if key in held])):
            if names:
                lines.append(title + ('; ' if en else '；').join(names))
        lines.append('Verify the running version, then report the result to the user.' if en else
                     '请先核对运行版本，再向用户汇报结果。')
    else:
        lines.append('The Caroline backend was restarted as planned and interrupted the turn you were '
                     'running. It is available again; continue that work.' if en else
                     'Caroline 后端已按计划重启，你正在执行的回合因此被中断。现在后端已恢复，请接着完成。')
    if row.get('asked'):
        lines.append(('The request you were handling: ' if en else '你当时在处理的要求：') + row['asked'])
    if operation:
        name = operation['tool'] + (f" ({operation['desc']})" if operation.get('desc') else '')
        lines.append(f'Still running when interrupted, outcome unknown: {name}' if en
                     else f'中断时仍在执行、结果未知的操作：{name}')
    if operation.get('risky'):
        lines.append('That operation may have external or irreversible effects. Check its state read-only '
                     'and ask the user before repeating it.' if en else
                     '该操作可能影响外部或无法撤销：只能先只读核对，重做前必须先问用户。')
    if row.get('children'):
        lines.append(f"{row['children']} one-shot agent run(s) you dispatched also stopped and will not resume."
                     if en else f"你派出的 {row['children']} 个一次性子运行也已停止，不会自动续接。")
    if row.get('interrupted', True):
        lines.append('First check read-only what already took effect, then continue from there instead of '
                     'starting over. If a publish, push, delete or send has an unknown outcome, ask the '
                     'user before repeating it.' if en else
                     '先只读核对哪些步骤已经生效，再从断点继续，不要从头重做。发布、推送、删除、对外发送等操作'
                     '如果结果不明，先问用户再决定是否重做。')
    body = '\n'.join(lines)
    tail = (TAIL_EN + '; Caroline sent it automatically after the restart. It is not from the user and '
            'grants no new authorization.' if en else
            TAIL + '，由 Caroline 在重启后自动代发，不是用户本人，不新增任何授权。')
    return body, (MODEL_HEAD_EN if en else MODEL_HEAD) + '\n\n' + body + tail


def deliver(home, box, facts):
    """Queue one notice per interrupted conversation. Call before mailbox recovery starts."""
    with _LOCK:
        value = _load(home)
        record = value.get('record')
        if not record or record.get('boot_id') == facts.get('boot_id'):
            return 0
        if record.get('state') not in ('accepted', 'final'):
            LOG.warning('Restart %s was never confirmed; no conversation is woken', record.get('operation_id'))
            _discard(home, value)
            return 0
        rows = record.get('sessions') or {}
        stale = not 0 <= time.time() - record.get('at', 0) <= _STALE_WAKE
        held = {sid for sid, row in rows.items() if stale or row.get('unexplained')
                or row.get('resumes', 1) > MAX_RESUMES}
        initiator = record.get('initiator') or ''
        name = (rows.get(initiator) or {}).get('title') or 'Caroline'
        for sid, row in rows.items():
            body, text = _text(sid, row, record, facts, held)
            head = (f'Restart notice · {name}' if row.get('locale') == 'en' else f'重启通知 · {name}')
            try:
                # Same id on a repeated attempt: re-queuing after a crash replaces the row.
                box.post_restart(sid, {
                    'id': uuid.uuid5(uuid.NAMESPACE_OID, record['operation_id'] + sid).hex,
                    'source': KEY, 'text': text, 'body': body, 'head': head,
                    'state': 'confirm' if sid in held else 'pending', 'depth': row.get('depth', 1),
                    'seq': row.get('seq', 0), 'resumes': row.get('resumes', 1),
                    'asked': row.get('asked') or '', 'interrupted': row.get('interrupted', True)})
            except Exception:
                LOG.exception('Unable to queue the restart notice for %s', sid)
        value['chains'] = {}
        _discard(home, value)
        return len(rows)
