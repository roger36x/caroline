"""Answer native permission requests without blocking the event consumer.

The consumer also acknowledges archive writes. If it waits for a person, the
bridge's archive acknowledgement expires and a finished turn is reported failed.
"""
import threading
from collections import deque


class PermissionWorker:
    """One request at a time, in arrival order: one visible card, one timer."""

    def __init__(self, ask, send, *, cancelled=None, on_request=None):
        self._ask = ask; self._send = send
        self._cancelled = cancelled or threading.Event()
        self._on_request = on_request
        self._condition = threading.Condition()
        self._queue = deque()
        self._thread = None
        self._error = None
        # Lets the asker retire a visible request once its turn has ended.
        self.withdrawn = threading.Event()

    def submit(self, row):
        if self._ask is None:
            self._reply(row, {'allow':False})
            return
        # Mark progress before the consumer sees any later row, not when the
        # worker happens to start: progress gates automatic replay.
        if self._on_request:
            self._on_request()
        with self._condition:
            self._queue.append(row)
            if self._thread is None:
                self._thread = threading.Thread(target=self._run, daemon=True,
                                                name='shepherd-permission')
                self._thread.start()
            self._condition.notify()

    def check(self):
        """Raise a callback or reply failure in the turn that owns it."""
        with self._condition:
            error, self._error = self._error, None
        if error is not None:
            raise error

    def close(self, timeout=2):
        """Drop unasked requests, withdraw the visible one, never reply late."""
        with self._condition:
            self.withdrawn.set()
            self._queue.clear()
            self._condition.notify()
            thread = self._thread
        if thread is not None:
            thread.join(timeout)

    def _reply(self, row, decision):
        if not isinstance(decision, dict):
            decision = {'allow':bool(decision)}
        self._send({'type':'permission_result','id':row['id'],**decision})

    def _run(self):
        while True:
            with self._condition:
                while not self._queue and not self.withdrawn.is_set():
                    self._condition.wait()
                if self.withdrawn.is_set():
                    return
                row = self._queue.popleft()
            try:
                if self._cancelled.is_set():
                    decision = {'allow':False,'message':'用户已中断'}
                else:
                    decision = self._ask({**row,'_withdrawn':self.withdrawn})
            except BaseException as exc:
                # Fail closed so the native tool ends, then fail the turn visibly.
                self._record(exc)
                decision = {'allow':False,'message':'审批处理失败'}
            if self.withdrawn.is_set():
                return
            try:
                self._reply(row, decision)
            except BaseException as exc:
                self._record(exc)
                return

    def _record(self, exc):
        with self._condition:
            if self._error is None:
                self._error = exc
