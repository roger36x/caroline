"""Keep a resident host's system prompt byte-stable between turns.

The system prompt is the head of the provider's cache prefix. Project memory is
rewritten after almost every turn, so binding the live copy there discards the
cached conversation at the start of the next turn. A host instead keeps the
project context it was created with; later changes reach the model as a short
notice beside the user's message, never by editing earlier turns.

Pure functions only. The resident pool owns the snapshot's lifetime.
"""
import hashlib
import json
import os
import time

# Follow the event log or sub-assistant activity; frozen with the host.
VOLATILE = ('memory', 'team')
JOIN = '\n\n---\n\n'
MEMORY_LIMIT = 600
TEAM_LIMIT = 1500
TITLE_LIMIT = 40
SHOWN = 4


def enabled():
    return os.environ.get('CAROLINE_CONTEXT_FREEZE', '1') != '0'


def _digest(value):
    return hashlib.sha256(json.dumps(value, ensure_ascii=False, sort_keys=True).encode()).hexdigest()


def snapshot_note(en=False, now=None):
    stamp = time.strftime('%Y-%m-%d %H:%M', time.localtime(now))
    if en:
        return (f'Snapshot taken {stamp} when this session process started. It is not refreshed as '
                'the event log grows; later changes arrive as a context update beside the user '
                'message, and the commands below return the latest copy.')
    return (f'以下是 {stamp} 建立本会话进程时的快照，之后不随流水刷新；此后的变化见用户消息旁的'
            '“上下文更新”，需要最新内容时用文中给出的命令查询。')


def delivered_state(memory_state, team_text):
    """What the model has been told so far; compared before sending another notice."""
    memory_state = memory_state or {}
    return {'covered_ts': str(memory_state.get('covered_ts') or ''),
            'failed': bool(memory_state.get('failed')),
            'marks': sorted([str(row['id']), str(row['state'])] for row in memory_state.get('marks') or ()),
            'overflow': sorted(str(row['id']) for row in memory_state.get('overflow') or ()),
            'team': _digest(str(team_text or ''))}


def plan(compose, segments, memory_state, en=False, now=None):
    """Return the fresh snapshot system text and the serializable freeze record.

    ``compose(scene)`` renders the system prompt for one project-context text, with
    per-turn material left out. ``stable`` covers everything a host must be rebuilt
    for: rules, role, linked directories. Volatile segments are excluded from it.
    """
    segments = [(str(kind), str(text)) for kind, text in segments or () if str(text or '').strip()]
    if not segments:
        return None
    scene = JOIN.join(text for _kind, text in segments)
    structural = JOIN.join(text for kind, text in segments if kind not in VOLATILE)
    team = JOIN.join(text for kind, text in segments if kind == 'team')
    system = compose(snapshot_note(en, now) + '\n\n' + scene)
    return {'system': system,
            'freeze': {'stable': _digest(compose(structural)),
                       'state': delivered_state(memory_state, team),
                       'memory': memory_state or None, 'team': team, 'en': bool(en)}}


def _clip(text, limit):
    return text if len(text) <= limit else text[:limit - 1].rstrip() + '…'


def update_text(previous, freeze):
    """Notice for changes since ``previous``; ``('', state)`` when nothing worth sending.

    A growing unread count alone is not a change: it moves with every event row and
    the snapshot already says it is not live.
    """
    current = freeze.get('state') or {}
    memory = freeze.get('memory') or {}
    en = bool(freeze.get('en'))
    previous = previous or {}
    lines = []
    if current.get('covered_ts') and current.get('covered_ts') != previous.get('covered_ts'):
        show = f"python3 .claude/skills/memory/scripts/mem_read.py show --id {memory.get('id', '')}"
        line = str(memory.get('line') or '')
        lines.append((f'Project memory was rewritten after the snapshot in the system prompt ({line}). '
                      f'Run `{show}` for the latest text.') if en else
                     f'项目记忆正文在系统提示的快照之后已重写（{line}）。需要最新正文时运行 `{show}`。')
    if current.get('failed') and not previous.get('failed'):
        lines.append('The latest project-memory rewrite failed; the previous text is kept.' if en
                     else '最近一次项目记忆整理失败，沿用上一版正文。')
    known = {tuple(row) for row in previous.get('marks') or ()}
    fresh = [row for row in memory.get('marks') or () if (str(row['id']), str(row['state'])) not in known]
    name = lambda row: _clip(str(row.get('title') or ''), TITLE_LIMIT)
    for row in fresh[:SHOWN]:
        if en:
            word = 'now settled' if row['state'] == 'closed' else 'uncertain'
            lines.append(f"- {name(row)} ({row['id']}): {word}")
        else:
            word = '已有办结依据' if row['state'] == 'closed' else '存疑'
            lines.append(f"- {name(row)}（{row['id']}）：{word}")
    old = set(previous.get('overflow') or ())
    loose = [row for row in memory.get('overflow') or () if str(row['id']) not in old]
    for row in loose[:max(0, SHOWN - len(fresh[:SHOWN]))]:
        lines.append(f"- {name(row)} ({row['id']}): open, not in the text" if en
                     else f"- {name(row)}（{row['id']}）：未结，不在正文中")
    rest = max(0, len(fresh) - SHOWN) + max(0, len(loose) - max(0, SHOWN - len(fresh[:SHOWN])))
    if rest:
        query = f"caroline-events claims --workflow {memory.get('ws', '')}"
        lines.append(f'- {rest} more: `{query}`' if en else f'- 其余 {rest} 项用 `{query}` 查看')
    parts = [_clip('\n'.join(lines), MEMORY_LIMIT)] if lines else []
    if current.get('team') != previous.get('team') and 'team' in previous:
        team = str(freeze.get('team') or '').strip()
        head = ('The sub-assistant roster or their open tasks changed. Latest:' if en
                else '子助理名单或其未完成任务有变化，最新如下：')
        parts.append(head + '\n\n' + _clip(team, TEAM_LIMIT) if team else
                     ('There are no sub-assistants now.' if en else '当前已没有子助理。'))
    return '\n\n'.join(parts), current
