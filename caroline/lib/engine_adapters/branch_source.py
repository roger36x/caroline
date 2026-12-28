"""The conversation a branch starts from, as ``ShepherdAdapter.fork_session`` sees it.

A source answers what the branch needs and is only read: ``row`` and ``engine``,
the ``options`` and managed ``selection`` to carry over, the settled ``cut`` with
the messages to show, the ``history`` to copy and its attachments. ``held()``
keeps new turns out while that happens.

``ShepherdBranch`` is a Shepherd Conversation. ``NativeBranch`` is a conversation
from before Shepherd became the only mode: it stays with its engine adapter,
nothing is converted, and only a sub-assistant can start from it.
"""
import base64
import copy
import threading
from contextlib import contextmanager
from urllib.parse import unquote

from shepherd.history_source import LedgerHistory, TranscriptHistory
from shepherd.image_content import image_block
from shepherd.store import Conflict, InvalidState


@contextmanager
def _exclusive(adapter, locks, sid, message):
    with adapter._lock:
        guard = locks.setdefault(sid, threading.Lock())
    if not guard.acquire(blocking=False):
        raise Conflict(message)
    try:
        yield
    finally:
        guard.release()


class ShepherdBranch:
    def __init__(self, adapter, sid):
        self.adapter, self.sid = adapter, sid
        adapter._agent_refuse_child(sid, '分支')
        adapter._require_execution(sid)

    @contextmanager
    def held(self):
        ad, sid = self.adapter, self.sid
        with _exclusive(ad, ad._turn_locks, sid, '当前回合尚未结束，请稍后分支'), \
                _exclusive(ad, ad._requested_switch_locks, sid, '正在切换引擎，请稍后分支'):
            with ad._lock:
                self.row = copy.deepcopy(ad.index.get(sid))
            if not self.row or self.row.get('shepherd_fork_pending'):
                raise Conflict('Shepherd 会话不存在')
            yield self

    def allow(self, assistant_parent):
        if self.row.get('model_selections') and not assistant_parent:
            raise Conflict('受管会话不能将历史分支到未授权的原生账号')
        if self.row.get('assistant_parent') and not assistant_parent:
            raise Conflict('临时子助理不能继续分支')

    def cut(self, msg_id=''):
        """``(message id, through_seq, messages)`` at *msg_id*, or at the latest settled reply."""
        ad, sid = self.adapter, self.sid
        state = ad.service.store.load_raw(sid)
        if (not state or state.get('active_turn') or state.get('pending_switch')
                or state.get('legacy_recoveries') or (not msg_id and ad.requests.blocking(sid))):
            raise Conflict('会话仍在执行、切换或恢复，请稍后分支')
        messages = ad.messages(sid)
        boundaries = {r.get('attempt_id', '').split(':', 1)[0]: r for r in state['turns']}
        for index in range(len(messages) - 1, -1, -1):
            info = messages[index].get('info') or {}
            if info.get('role') != 'assistant' or not info.get('id') or (msg_id and info['id'] != msg_id):
                continue
            boundary = boundaries.get('attempt_' + str(info.get('seq') or ''))
            if (boundary and boundary['outcome'] == 'completed'
                    and (msg_id or boundary['history_state'] == 'available')):
                end = index + 1
                # A sub-assistant continues the current context: show it was cleared.
                while (not msg_id and end < len(messages)
                       and (messages[end].get('info') or {}).get('compact')):
                    end += 1
                return info['id'], boundary['seq'], messages[:end]
            if msg_id:
                raise Conflict('只能从已完成并校验的回复创建分支')
        raise Conflict('没有已完成并可校验的回复可用于分支')

    @property
    def engine(self):
        return self.adapter.selected_engine(self.sid)

    def options(self):
        opts = self.adapter.session_options(self.sid, engine=self.engine)
        observed = (self.row.get('engine_models') or {}).get(self.engine)
        return opts, observed

    def selection(self):
        return self.adapter._child_model_selection(self.row, self.engine)

    def history(self):
        return LedgerHistory(self.adapter.service, self.sid)


class NativeBranch:
    def __init__(self, adapter, sid):
        self.adapter, self.sid = adapter, sid
        self.engine = adapter.name

    @contextmanager
    def held(self):
        ad, sid = self.adapter, self.sid
        with _exclusive(ad, ad._turn_locks, sid, '当前回合尚未结束，请稍后分支'):
            with ad._lock:
                self.row = copy.deepcopy(ad.index.get(sid))
            if not self.row:
                raise Conflict('主助理的对话不存在')
            state = ad.turn_state(sid)
            if state.get('state') != ad.TURN_READY or state.get('compacting'):
                raise Conflict('当前回合尚未结束，请稍后分支')
            yield self

    def allow(self, assistant_parent):
        if not assistant_parent:
            raise Conflict('旧版本创建的对话只支持新建子助理')

    def cut(self, msg_id=''):
        """Number the stored turns from 1, so message and turn records agree in the child."""
        turns, shown = [], []
        for message in self.adapter.messages(self.sid):
            info = message.get('info') or {}
            if self.adapter._turn_start(message):
                turns.append({'seq': len(turns) + 1, 'outcome': 'unknown', 'reply': '',
                              'input': self._input(message), 'settled_at': (info.get('at') or 0) / 1000})
            elif not turns:
                continue              # The store keeps recent turns; this one lost its question.
            turn = turns[-1]
            info = {**{k: v for k, v in info.items() if k != 'engine_sid'}, 'seq': turn['seq']}
            shown.append({**message, 'info': info})
            if info.get('role') != 'assistant':
                continue
            info.setdefault('engine', self.engine)
            text = '\n\n'.join(p['text'] for p in message.get('parts') or []
                                if p.get('type') == 'text' and str(p.get('text') or '').strip())
            turn['reply'] = '\n\n'.join(filter(None, (turn['reply'], text)))
            status = (info.get('terminal') or {}).get('status')
            turn['outcome'] = ('interrupted' if info.get('interrupted') else 'failed' if info.get('failed')
                               else 'unknown' if info.get('local_only')
                               else status or ('completed' if text else 'unknown'))
            turn['settled_at'] = (info.get('done_at') or info.get('at') or 0) / 1000 or turn['settled_at']
            turn['reply_id'], turn['shown'] = info.get('id'), len(shown)
        last = next((t for t in reversed(turns) if t['outcome'] == 'completed' and t.get('reply_id')), None)
        if last is None:
            raise Conflict('主助理还没有已完成的回复，请先完成一轮对话')
        self._turns = turns[:last['seq']]
        return last['reply_id'], last['seq'], shown[:last['shown']]

    def _input(self, message):
        content = []
        for part in message.get('parts') or []:
            if part.get('type') == 'text' and str(part.get('text') or '').strip():
                content.append({'type': 'input_text', 'text': part['text']})
            elif part.get('type') in ('image', 'file'):
                content.append(self._attachment(part))
        return content or [{'type': 'input_text', 'text': '[本轮没有文字输入]'}]

    def _attachment(self, part):
        path = self.adapter.asset_path(self.sid, unquote(str(part.get('url') or '').rsplit('/', 1)[-1]))
        if part.get('type') == 'image' and path:
            try:
                with open(path, 'rb') as stream:
                    return image_block(base64.b64encode(stream.read()).decode('ascii'),
                                       part.get('media_type') or 'image/png')
            except (OSError, InvalidState):
                pass
        return {'type': 'input_text', 'text': '[附件未带入：%s]' % (part.get('name') or part['type'])}

    def options(self):
        return self.adapter.effective_options(self.sid), None

    def selection(self):
        return None                   # Managed connections exist only on Shepherd Conversations.

    def history(self):
        return TranscriptHistory(self.sid, self.engine, self._turns)


def branch_source(shepherd, sid, owner=None):
    return (ShepherdBranch if owner is None or owner is shepherd else NativeBranch)(owner or shepherd, sid)
