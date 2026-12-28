"""One unread notice per directed conversation pair, not a prompt FIFO.

Only the backend writes slots. Never hold a mailbox lock while calling an
adapter: admission, deletion and turn completion have their own locks.
"""
from contextlib import contextmanager
import copy
import json
import logging
import re
import threading
import time
import uuid

import peer_mailbox
import restart_resume
from peer_message import hourly_hops, merge_notices, notice_body, send_body

LOG = logging.getLogger(__name__)
_SID = re.compile(r'adp_[a-zA-Z0-9_-]{1,150}')
_MAX_TARGETS, _MAX_SOURCES = 3, 4
# Automatic hops between assistants before a person must confirm; a person speaking or
# confirming starts the count again. Besides the hourly limit, which is a setting, the
# fixed total stops a slow exchange that never reaches it.
TOTAL_HOPS, _HOUR = 200, 3600
_GRACE = 1.5  # allow ready SSE to reach a page that has a local queue


def _recent(hops, now):
    return [t for t in hops or () if isinstance(t, (int, float)) and 0 <= now - t < _HOUR]


def _over(depth, hops, limit):
    """Why hop number `depth`, with `hops` before it in the last hour, needs a person."""
    if depth > TOTAL_HOPS:
        return {'reason': 'total', 'count': TOTAL_HOPS}
    if limit and len(hops) >= limit:
        return {'reason': 'hour', 'count': len(hops)}
    return None


class SlotError(Exception):
    def __init__(self, message, status=409):
        super().__init__(message)
        self.status = status


class PeerSlots:
    def __init__(self, home, bus, owner):
        self.home = home
        self.root = peer_mailbox._root(home) / 'slots'
        self.bus = bus
        self.owner = owner
        self._lock = threading.RLock()
        self._timers = {}
        self._working = set()
        self._leases = {}
        self._not_before = {}
        self._pending = set()

    def _path(self, sid):
        if not isinstance(sid, str) or not _SID.fullmatch(sid):
            raise SlotError('会话号无效', 400)
        return self.root / (sid + '.json')

    def _read(self, sid):
        try:
            data = json.loads(self._path(sid).read_text(encoding='utf-8'))
        except FileNotFoundError:
            return {'revision': 0, 'rows': {}}
        if not isinstance(data.get('rows'), dict) or len(data['rows']) > _MAX_SOURCES + 1:
            raise ValueError('留言信箱格式异常')
        return data

    @contextmanager
    def _edit(self, sid):
        with self._edit_data(sid) as data:
            yield data['rows']

    @contextmanager
    def _edit_data(self, sid):
        with self._lock, peer_mailbox._locked(self.root):
            data = self._read(sid)
            rows = data['rows']
            before = copy.deepcopy(data)
            yield data
            if data == before:
                return
            data['revision'] += 1
            peer_mailbox._write(self._path(sid), data, durable=True)
            if rows:
                self._pending.add(sid)
            else:
                self._pending.discard(sid)
                self._not_before.pop(sid, None)
            self.bus.publish({'type': 'session.notices', 'properties': {
                'sessionID': sid, 'notices': self._public(data)}})

    @staticmethod
    def _public(data):
        return {'revision': data['revision'], 'items': [
            {'id': row['id'], 'source': row['source'], 'head': row['head'],
             'preview': notice_body(row)[:160], 'state': row['state'],
             **({'held': row['held']} if row.get('held') else {})}
            for row in data['rows'].values()]}

    def snapshot(self, sid):
        with self._lock:
            return self._public(self._read(sid))

    def recover(self):
        for path in self.root.glob('adp_*.json'):
            sid = path.stem
            try:
                with self._lock:
                    if self._read(sid)['rows']:
                        self._pending.add(sid)
                        self._schedule(sid, 5)
            except Exception:
                LOG.exception('Unable to recover peer inbox %s', sid)

    def forget(self, sid):
        """Drop undelivered payloads in both directions when a session is deleted."""
        with self._lock:
            self._leases.pop(sid, None)
            for target in list(self._pending):
                with self._edit(target) as rows:
                    if target == sid:
                        rows.clear()
                    else:
                        rows.pop(sid, None)

    def priority(self, sid, page, seq, pending):
        # No drafts or attachments. Per-page sequence numbers fence delayed POSTs.
        if (not isinstance(page, str) or not re.fullmatch(r'[a-zA-Z0-9_-]{1,64}', page)
                or type(seq) is not int or seq < 1 or type(pending) is not bool):
            raise SlotError('待发状态无效', 400)
        with self._lock:
            now = time.monotonic()
            pages = self._leases.setdefault(sid, {})
            for key, (_, expires, _) in list(pages.items()):
                if expires <= now:
                    del pages[key]
            if seq <= pages.get(page, (0,))[0]:
                return
            if page not in pages and len(pages) >= 64:
                raise SlotError('待发页面过多')
            pages[page] = (seq, now + 45, pending)
            if not pending:
                self._schedule(sid, _GRACE)

    def _user_waiting(self, sid):
        now = time.monotonic()
        return (now < self._not_before.get(sid, 0) or any(
            pending and expires > now for _, expires, pending in self._leases.get(sid, {}).values()))

    def boundary(self, sid, clean):
        """Called before ready is published. An interrupted turn must not restart itself."""
        with self._lock:
            if sid not in self._pending:
                return
            self._not_before[sid] = time.monotonic() + _GRACE
            if not clean:
                with self._edit(sid) as rows:
                    for row in rows.values():
                        if row['state'] == 'pending':
                            row['state'] = 'paused'
            self._schedule(sid, _GRACE)

    def send(self, sid, source, text, head, replace=False):
        self._path(source)
        self._path(sid)
        if (sid == source or type(replace) is not bool or not isinstance(head, str)
                or not isinstance(text, str) or len(text) > 32768):
            raise SlotError('留言参数无效或正文过长', 400)
        try:
            if not send_body(text, source).strip():
                raise ValueError('留言不能为空')
        except ValueError as exc:
            raise SlotError(str(exc), 400) from exc
        sender, target = self.owner(source), self.owner(sid)
        if not sender or not target:
            raise SlotError('找不到发送方或目标会话', 404)
        ctx = sender._live.get(source)
        if not ctx or ctx.get('aborted'):
            raise SlotError('发送方没有正在执行的回合')
        # Only a backend-issued delivery request can carry automatic wake depth.
        from workbench import _wb_state_read
        rid, now = ctx.get('client_request_id') or '', time.time()
        parent = restart_resume._NOTICE.fullmatch(rid)
        depth = (int(parent[1]) if parent else 0) + 1
        hops = _recent(self._chain(source, rid), now) if parent else []
        held = _over(depth, hops, hourly_hops(_wb_state_read()))
        state = 'confirm' if held else 'pending'
        item = {'id': uuid.uuid4().hex, 'source': source, 'text': text,
                'head': ' '.join(head.split())[:240] or source, 'state': state,
                'depth': min(depth, TOTAL_HOPS), 'hops': hops if held else hops + [now]}
        if held:
            item['held'] = held
        with self._edit(sid) as rows:
            if (sender._live.get(source) is not ctx or ctx.get('aborted')
                    or sid not in target.index or source not in sender.index):
                raise SlotError('发送回合或目标会话已失效')
            sent = ctx.setdefault('_notice_targets', [])
            if source in rows:
                if rows[source]['state'] in ('dispatching', 'unknown'):
                    raise SlotError('上一条留言正在核对投递结果，不能替换')
                if not replace:
                    raise SlotError('上一条留言尚未消费；如需更新请用 --replace')
            elif replace:
                raise SlotError('没有可替换的未读留言')
            elif sid in sent:
                raise SlotError('本回合已向该目标投递过，请勿重复发送')
            if sid not in sent and len(sent) >= _MAX_TARGETS:
                raise SlotError('每回合最多向 3 个目标发送留言')
            if source not in rows and len(rows.keys() - {restart_resume.KEY}) >= _MAX_SOURCES:
                raise SlotError('目标已有 4 个留言来源，请稍后再发')
            rows[source] = item
            if sid not in sent:
                sent.append(sid)
        if state == 'pending':
            self._schedule(sid, 0.15)
        return {'status': state, 'id': item['id'], 'replaced': replace}

    def _chain(self, sid, rid):
        """Hop times behind the notice turn `rid`, kept beside the inbox of its recipient."""
        chain = self._read(sid).get('chain') or {}
        return chain.get('hops') or [] if rid and chain.get('rid') == rid else []

    @staticmethod
    def _release(row, depth, hops):
        row.pop('held', None)
        row.update(state='pending', depth=depth, hops=hops)

    def user_spoke(self, sid):
        """The person is present in this conversation: count from zero and stop holding."""
        with self._lock:
            if sid not in self._pending:
                return
            with self._edit(sid) as rows:
                for row in rows.values():
                    if row['state'] == 'confirm' and row.get('held'):
                        self._release(row, 1, [time.time()])
            self._schedule(sid, _GRACE)

    def limit_changed(self):
        """A raised hourly limit also lets through what the old one was holding."""
        from workbench import _wb_state_read
        limit, now = hourly_hops(_wb_state_read()), time.time()
        with self._lock:
            for sid in list(self._pending):
                with self._edit(sid) as rows:
                    for row in rows.values():
                        hops = _recent(row.get('hops'), now)
                        if (row['state'] == 'confirm' and (row.get('held') or {}).get('reason') == 'hour'
                                and not _over(row['depth'], hops, limit)):
                            self._release(row, row['depth'], hops + [now])
                self._schedule(sid, _GRACE)

    def post_restart(self, sid, item):
        """Backend-owned row; recover() schedules it, so posting twice cannot run twice."""
        with self._edit_data(sid) as data:
            # The interrupted turn was this inbox's last notice when their depths match.
            chain = data.get('chain') or {}
            last = restart_resume._NOTICE.fullmatch(chain.get('rid') or '')
            if last and item.get('depth', 1) > 1 and int(last[1]) == item['depth']:
                item = {**item, 'hops': chain.get('hops') or []}
            data['rows'][restart_resume.KEY] = item

    def action(self, sid, item_id, action):
        with self._edit(sid) as rows:
            row = next((r for r in rows.values() if r['id'] == item_id), None)
            if not row:
                raise SlotError('留言已被更新或投递，请核对当前列表')
            if row['state'] == 'dispatching':
                raise SlotError('已开始投递，不能撤回')
            if action == 'withdraw' and row['state'] != 'unknown':
                del rows[row['source']]
            elif action == 'confirm' and row['state'] in ('confirm', 'paused'):
                self._release(row, 1, [time.time()])
                if 'resumes' in row:
                    row['resumes'] = 1  # The user vouched for continuing this work.
            else:
                raise SlotError('当前状态不允许此操作')
        self._schedule(sid, _GRACE)
        return self.snapshot(sid)

    def _schedule(self, sid, delay):
        with self._lock:
            if sid not in self._pending:
                return
            old = self._timers.get(sid)
            now = time.monotonic()
            due = max(now + delay, self._not_before.get(sid, 0))
            if old and now <= old[0] <= due and old[0] >= self._not_before.get(sid, 0):
                return
            if old:
                old[1].cancel()
            timer = threading.Timer(due - now, self._tick, args=(sid,))
            timer.daemon = True
            self._timers[sid] = (due, timer)
            timer.start()

    def _tick(self, sid):
        with self._lock:
            if self._timers.get(sid, (None, None))[1] is not threading.current_thread():
                return
            self._timers.pop(sid)
            if sid in self._working:
                self._schedule(sid, 1)
                return
            self._working.add(sid)
        try:
            delay = self.drain(sid)
        except Exception:
            LOG.exception('Peer inbox dispatch failed for %s', sid)
            delay = 15
        finally:
            with self._lock:
                self._working.discard(sid)
        if delay is not None:
            self._schedule(sid, delay)

    @staticmethod
    def _ready(ad, sid):
        if (sid not in ad.index or ad._live.get(sid) or ad._peer_blocks.get(sid)
                or getattr(ad, '_shutting_down', False)):
            return False
        state = ad.turn_state(sid)
        if (state.get('state') != 'ready' or state.get('compacting') or state.get('asks')
                or (state.get('recall') or {}).get('phase') not in (None, 'done')
                or (state.get('peer') or {}).get('active')):
            return False
        if ad.name == 'shepherd':
            current = ad.service.coordinator.state(sid) or {}
            if ad._active_turn(current) or current.get('pending_switch') or current.get('tombstone'):
                return False
        elif ad.delivery and ad.delivery.unresolved(sid):
            return False
        return True

    def idle(self, sid):
        """Same readiness rule for scheduled messages: never overtake the user's own input."""
        ad = self.owner(sid)
        return bool(ad and self._ready(ad, sid) and not self._user_waiting(sid))

    def _settle(self, sid, rid, status):
        # Only a definitive refusal can produce another dispatch. A crash between
        # slot claim and HTTP admission is not proof the prompt never ran.
        with self._edit(sid) as rows:
            for key, row in list(rows.items()):
                if row.get('request') != rid:
                    continue
                if status in ('started', 'dispatched', 'finished'):
                    del rows[key]
                elif status in ('rejected', 'cancelled', 'pending'):
                    row.pop('request')
                    row['state'] = 'pending' if status == 'pending' else 'paused'
                elif status not in ('accepted', 'preparing', 'storing', 'stored'):
                    row['state'] = 'unknown'

    def drain(self, sid):
        """Return delay for a pending target only. Empty/confirmation-only inboxes sleep."""
        ad = self.owner(sid)
        if not ad:
            return 30
        rows = self._read(sid)['rows'].values()
        rid = next((r['request'] for r in rows if 'request' in r), None)
        if rid:
            status = ad.request_status(sid, rid)['status']
            self._settle(sid, rid, status)
            return 1 if status in ('started', 'dispatched', 'finished', 'rejected', 'cancelled') else 10
        if not any(r['state'] == 'pending' for r in rows):
            return None
        if not self._ready(ad, sid):
            return 15  # recovery/compaction may complete without an ordinary ready event
        restart = next((r for r in rows if r['source'] == restart_resume.KEY
                        and r['state'] == 'pending'), None)
        if restart and restart_resume.superseded(ad, sid, restart):
            with self._edit(sid) as current:
                if (current.get(restart_resume.KEY) or {}).get('id') == restart['id']:
                    del current[restart_resume.KEY]
            LOG.info('Restart notice for %s dropped: the conversation already moved on', sid)
            return 1
        from workbench import _wb_state_read
        import self_update

        def options():
            engine = ad.session_engine(sid) if hasattr(ad, 'execution_options') else ad.name
            legacy = _wb_state_read().get('engine_opts', {}).get(engine, {})
            return getattr(ad, 'execution_options', ad.session_options)(sid, legacy)

        with self_update.admit_work(user_activity=False) as admitted:
            if not admitted:
                return 15
            opts = options()
            locale = ad.session_locale(sid)
            with self._edit_data(sid) as data:
                current = data['rows']
                if self._user_waiting(sid) or ad._live.get(sid) or ad._peer_blocks.get(sid):
                    return 5
                if any('request' in r for r in current.values()):
                    return 1
                batch = [r for r in current.values() if r['state'] == 'pending']
                if not batch:
                    return None
                text, head = merge_notices(batch, locale)
                rid = 'notice_%d_%s' % (max(r['depth'] for r in batch), uuid.uuid4().hex)
                now = time.time()
                data['chain'] = {'rid': rid, 'hops': max((_recent(r.get('hops'), now) for r in batch), key=len)}
                for row in batch:
                    if row['source'] == restart_resume.KEY:
                        restart_resume.dispatched(self.home, sid, rid, row)
                    row.update(state='dispatching', request=rid)
            try:
                receipt = ad.prompt_async(sid, text, opts, [], refresh_opts=options,
                                          peer_head=head, client_request_id=rid)
            except Exception as exc:
                if getattr(exc, 'code', '') in ('request_pending', 'session_busy'):
                    self._settle(sid, rid, 'pending')
                    return 5
                LOG.warning('Peer admission %s: %s', sid, type(exc).__name__)
                receipt = ad.request_status(sid, rid)
            self._settle(sid, rid, (receipt or {}).get('status'))
        return 1
