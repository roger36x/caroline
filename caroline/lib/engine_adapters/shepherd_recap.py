"""Recap belongs to the public Conversation, never to a mutable active worker."""
import copy
import time

from .recap import _want_autotitle


class ShepherdRecapMixin:
    def _recap_temporary(self, sid):
        return bool((self.index.get(sid) or {}).get('assistant_parent'))

    def _recap_request_env(self, sid):
        # A temporary assistant records journal entries like its parent, so an
        # explicit request is honoured; never inherit a stale marker.
        return {**super()._recap_request_env(sid), 'CAROLINE_TEMPORARY_ASSISTANT': ''}

    def _recap_journal(self, sid, seq, text):
        if not self._recap_temporary(sid):
            return super()._recap_journal(sid, seq, text)
        # A temporary assistant contributes journal entries only. The legacy
        # journal.md stays with the main conversation; the session keeps its
        # own latest recap for display.
        with self._lock:
            row = self.index.get(sid)
            if row is not None:
                row['recap'] = {'text': text, 'updated': int(time.time() * 1000), 'seq': seq}
                self._save_index()

    def _recap_project_event(self, sid, seq, event, snap=None):
        # Its tasks change only by explicit command and are accepted by the parent.
        if not self._recap_temporary(sid):
            super()._recap_project_event(sid, seq, event, snap)

    def _recap_snapshot(self, sid, ctx):
        snap = super()._recap_snapshot(sid, ctx)
        # Private IDs may only travel to the isolated native generator, not title
        # aliases, public session indexes, journal attribution or task events.
        snap['engine_sid'] = ''
        active = self.service.active(sid)
        snap['_shepherd_source'] = copy.deepcopy(active)
        # Previously unsupported conversations get one chance on their next clean
        # boundary, regardless of age; existing/manual names still win.
        snap['want_title'] = _want_autotitle(sid, 1, '')
        return snap

    def _recap_context_ready(self, sid, snap):
        if (self.index.get(sid) or {}).get('model_selections'):
            return False
        expected = snap.get('_shepherd_source') or {}
        try:
            state = expected['state']
            stable = bool(expected.get('binding') and expected.get('lease')
                          and state.get('committed_offset', 0) > 0
                          and not state.get('inflight') and not state.get('pending_switch'))
            if snap.get('source') == getattr(self, 'SRC_PEER', 'peer'):
                # Peer asks are bound to this immutable coordinator snapshot.
                # Once their disposable native view is prepared, later user
                # turns may advance the live conversation without invalidating it.
                return stable and sid in self.index
            current = self.service.active(sid)
            return stable and current == expected
        except Exception:
            return False

    def _recap_ref(self, sid, seq, snap):
        # Shepherd history seq is the committed turn count, not the adapter generation.
        try:
            turn = int(((snap or {}).get('_shepherd_source') or {})['state']['committed_offset'])
        except Exception:
            turn = 0
        return f'{sid}#{turn}' if turn > 0 else str(sid or '')

    def recap_generate(self, sid, run, snap):
        from shepherd.recap import generate
        if not self._recap_context_ready(sid, snap):
            raise RuntimeError('Shepherd recap 来源已变化')
        return generate(self, sid, run, snap)

    def _recap_accept(self, sid, seq, snap, run):
        if not self._recap_context_ready(sid, snap):
            raise RuntimeError('Shepherd recap 来源已变化，结果未提交')
