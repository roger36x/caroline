"""Small stdio-transparent supervisor for Caroline-owned native writers.

The supervisor is the process-group leader recorded by the caller. If Caroline is
killed (including SIGKILL), it kills its own group; no PID search or model retry.
An optional flock is inherited by the native writer, so killing the supervisor
cannot release the session fence while that writer is still exiting.
"""
import oscompat  # noqa: F401  Windows 上补齐 POSIX 语义(fcntl、进程组、O_NOFOLLOW 等)
import os
import hashlib
import signal
import select
import subprocess
import sys
import threading
import time


def writer_lock_path(directory, session_id):
    """One filename contract for writer acquisition, liveness and deletion."""
    name = str(session_id)
    if oscompat.IS_WINDOWS and any(c in name for c in '<>:"/\\|?*'):
        name = 'writer-' + hashlib.sha256(name.encode('utf-8')).hexdigest()
    return os.path.join(os.fspath(directory), name + '.native-writer.lock')


def command(argv, *, lock_path='', cwd=''):
    """Build the safe supervisor command; the supervisor, not Caroline, enters cwd.

    Keeping the outer Popen out of a task directory closes the pre-watchdog gap
    where Python could block in child chdir/exec before returning a process handle.
    """
    return [sys.executable, os.path.abspath(__file__), str(os.getpid()),
            str(lock_path), os.fspath(cwd) if cwd else '', '--', *argv]


def _libproc():
    """libproc handle on Darwin, else None; resolved once per supervisor."""
    global _LIBPROC
    if _LIBPROC is None:
        _LIBPROC = False
        if sys.platform == 'darwin':
            try:
                import ctypes
                lib = ctypes.CDLL('/usr/lib/libproc.dylib')
                lib.proc_listchildpids.argtypes = [ctypes.c_int, ctypes.c_void_p, ctypes.c_int]
                lib.proc_listchildpids.restype = ctypes.c_int
                _LIBPROC = lib
            except (OSError, AttributeError):
                pass
    return _LIBPROC or None


_LIBPROC = None


def _child_pids(pid):
    """Direct children (zombies included) via libproc; None when unavailable."""
    lib = _libproc()
    if lib is None:
        return None
    import ctypes
    size = 64
    while True:
        buf = (ctypes.c_int * size)()
        count = lib.proc_listchildpids(int(pid), buf, ctypes.sizeof(buf))
        if count < 0:
            return None
        if count < size or size >= 65536:
            return [child for child in buf[:count] if child > 0]
        size *= 4


def _parent_group(pid):
    try:
        from process_birth import darwin_parent_group
        return darwin_parent_group(int(pid))
    except Exception:
        return None


def _native_descendants(root_pid, visit=None):
    """Return {pid: pgid} below *root_pid* without spawning ps; None if unsupported.

    *visit(pid)* runs before a process's children are listed, so a fork that
    happens after the listing is reported by the kevent it registers.
    """
    root = int(root_pid)
    pending, found = [root], {}
    while pending:
        parent = pending.pop()
        if visit is not None:
            visit(parent)
        children = _child_pids(parent)
        if children is None:
            if parent != root:
                continue  # exited during the walk; the root decides support
            return None
        for child in children:
            if child == root or child in found:
                continue
            info = _parent_group(child)
            found[child] = info[1] if info else 0
            pending.append(child)
    return found


def _ps_descendant_groups(root_pid):
    try:
        out = subprocess.run(['ps', '-axo', 'pid=,ppid=,pgid='], capture_output=True,
                             text=True, timeout=2, check=False).stdout
    except Exception:
        return set()
    children = {}
    groups = {}
    for line in out.splitlines():
        try:
            pid, ppid, pgid = (int(value) for value in line.split())
        except (TypeError, ValueError):
            continue
        children.setdefault(ppid, []).append(pid)
        groups[pid] = pgid
    pending, descendants = [int(root_pid)], set()
    while pending:
        parent = pending.pop()
        for child in children.get(parent, ()):
            if child in descendants:
                continue
            descendants.add(child); pending.append(child)
    own = os.getpgrp()
    return {groups[pid] for pid in descendants if groups.get(pid) and groups[pid] != own}


def _descendant_process_groups(root_pid):
    """Return detached process groups below *root_pid* without touching peers."""
    found = _native_descendants(root_pid)
    if found is None:
        return _ps_descendant_groups(root_pid)
    own = os.getpgrp()
    return {pgid for pgid in found.values() if pgid and pgid != own}


def _kill_owned_descendants(root_pid, known_groups=(), known_pids=None):
    """Kill descendants without signalling the supervisor's own group."""
    detached = set(known_groups) | _descendant_process_groups(root_pid)
    for pgid in detached:
        try: os.killpg(pgid, signal.SIGKILL)
        except (ProcessLookupError, PermissionError, OSError): pass
    # Descendants seen by the tracker may have been reparented by a double fork.
    # Verify the birth identity before signalling so a stale PID can never hit a peer.
    for pid, token in dict(known_pids or {}).items():
        if _same_process(pid, token):
            try: os.kill(pid, signal.SIGKILL)
            except (ProcessLookupError, PermissionError, OSError): pass


def _kill_owned_tree(root_pid, known_groups=(), known_pids=None):
    _kill_owned_descendants(root_pid, known_groups, known_pids)
    try: os.killpg(os.getpgrp(), signal.SIGKILL)
    except (ProcessLookupError, PermissionError, OSError): pass


def _diagnose(message):
    print(f'Caroline native writer: {message}', file=sys.stderr, flush=True)


class _Tracker:
    """Descendant tracking for the supervisor.

    Darwin: kqueue NOTE_FORK/NOTE_EXIT on every known descendant plus the parent,
    and a libproc tree walk on each wake (event or IDLE_TIMEOUT). macOS rejects
    NOTE_TRACK with ENOTSUP, so children are re-registered explicitly.
    Elsewhere, or if the kernel path fails: the original 50 ms ps polling.
    """
    IDLE_TIMEOUT = 1.0
    POLL_TIMEOUT = .05

    def __init__(self, root_pid, parent_pid):
        self.root = int(root_pid)
        self.groups = set()
        self.pids = {}  # pid -> birth token, used to kill reparented descendants
        self.watched = set()
        self.queue = None
        self.lock = threading.RLock()
        if not (sys.platform == 'darwin' and hasattr(select, 'kqueue')):
            return
        if _libproc() is None:
            _diagnose('libproc unavailable; falling back to ps polling')
            return
        try:
            self.queue = select.kqueue()
        except OSError as exc:
            _diagnose(f'kqueue unavailable ({exc}); falling back to ps polling')
            return
        if not self._watch(self.root):
            _diagnose('kqueue process events rejected; falling back to ps polling')
            self.queue.close(); self.queue = None
            return
        self.watched.add(self.root)
        self._watch(parent_pid, exit_only=True)  # failure: parent already gone, getppid sees it

    def _watch(self, pid, exit_only=False):
        notes = select.KQ_NOTE_EXIT if exit_only else select.KQ_NOTE_FORK | select.KQ_NOTE_EXIT
        flags = select.KQ_EV_ADD | select.KQ_EV_ENABLE | select.KQ_EV_CLEAR
        try:
            self.queue.control([select.kevent(pid, filter=select.KQ_FILTER_PROC,
                                              flags=flags, fflags=notes)], 0, 0)
            return True
        except OSError:
            return False

    def _visit(self, pid):
        if pid in self.watched:
            return
        self.watched.add(pid)
        self._watch(pid)  # setuid or exiting children may refuse; the walk still sees them
        token = _start_token(pid)
        if token:
            self.pids[pid] = token

    def refresh(self):
        with self.lock:
            if self.queue is not None:
                found = _native_descendants(self.root, self._visit)
                if found is not None:
                    own = os.getpgrp()
                    self.groups.update(g for g in found.values() if g and g != own)
                    return
            self.groups.update(_ps_descendant_groups(self.root))

    def _apply(self, events):
        note_exit = select.KQ_NOTE_EXIT
        with self.lock:
            for event in events:
                if event.fflags & note_exit:
                    pid = int(event.ident)
                    self.watched.discard(pid)
                    self.pids.pop(pid, None)

    def wait(self):
        """Block until a process event or the idle timeout, then rescan."""
        if self.queue is None:
            time.sleep(self.POLL_TIMEOUT)
        else:
            try:
                self._apply(self.queue.control(None, 128, self.IDLE_TIMEOUT))
            except OSError:
                time.sleep(self.POLL_TIMEOUT)
        self.refresh()

    def snapshot(self):
        """Drain queued events, rescan, and return copies safe to use while the watcher runs."""
        with self.lock:
            if self.queue is not None:
                try:
                    self._apply(self.queue.control(None, 128, 0))
                except OSError:
                    pass
            self.refresh()
            return set(self.groups), dict(self.pids)


def _start_token(pid):
    try:
        from shepherd.recovery import _process_start_token
        return _process_start_token(int(pid))
    except Exception:
        return ''


def _same_process(pid, token):
    return bool(token and _start_token(pid) == token)


def protect(proc):
    """Adapter kill/drop stops only the exact registered supervisor."""
    pid = getattr(proc, 'pid', None)
    if isinstance(pid, int) and pid > 0:
        token = _start_token(pid)
        def kill():
            if proc.poll() is not None or not _same_process(pid, token):
                return
            try:
                os.kill(pid, signal.SIGTERM)  # supervisor enumerates detached child groups
            except ProcessLookupError:
                return
            try:
                proc.wait(timeout=3)
            except Exception:
                if not _same_process(pid, token):
                    return
                try: os.killpg(pid, signal.SIGKILL)
                except ProcessLookupError: pass
        proc.kill = kill
        proc._desk_start_token = token
    return proc


def _acquire_writer_lock(lock_path):
    fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
    deadline = time.monotonic() + 2
    while True:
        try:
            oscompat.lock_file(fd, exclusive=True, blocking=False)
            return fd
        except BlockingIOError:
            if time.monotonic() >= deadline:
                os.close(fd)
                raise RuntimeError('Pi previous writer is still stopping; retry after it exits')
            time.sleep(.05)


def _windows_main(parent, lock_path, child_cwd, argv):
    """Windows：writer 放进 KILL_ON_JOB_CLOSE 作业。

    本进程被结束（包括 TerminateProcess）时作业句柄随之关闭，writer 及其后代一并结束；
    父进程（Caroline 后端）退出时主动结束作业。Windows 没有可继承的 flock，锁由本进程持有，
    直到 writer 退出或作业被结束。
    """
    job = oscompat.Job()
    fd = None
    try:
        if lock_path:
            fd = _acquire_writer_lock(lock_path)
        oscompat.watch_parent(parent, job.terminate)
        if not oscompat.process_alive(parent):
            return 1
        child = subprocess.Popen(argv, cwd=child_cwd or None)
        try:
            job.assign(child)
        except OSError:
            child.kill()
            raise
        result = child.wait()
        return result if result >= 0 else 128 - result
    except Exception as exc:
        print(f'Caroline native writer: {exc}', file=sys.stderr, flush=True)
        return 1
    finally:
        if fd is not None:
            os.close(fd)
        job.close()


def main():
    parent = int(sys.argv[1])
    lock_path = sys.argv[2]
    # Accept the old argv shape for an in-flight installed bridge, while every
    # new caller passes the target cwd explicitly to the supervisor.
    if len(sys.argv) > 3 and sys.argv[3] == '--':
        child_cwd = ''
        argv = sys.argv[4:]
    else:
        child_cwd = sys.argv[3] if len(sys.argv) > 3 else ''
        if len(sys.argv) < 5 or sys.argv[4] != '--':
            raise RuntimeError('owned writer requires an argv')
        argv = sys.argv[5:]
    if oscompat.IS_WINDOWS:
        if not argv:
            raise RuntimeError('owned writer requires an argv')
        return _windows_main(parent, lock_path, child_cwd, argv)
    import fcntl
    if not argv or os.getpgrp() != os.getpid():
        raise RuntimeError('owned writer requires a dedicated process group')
    # Native RPC cancellation is the graceful path. OS termination is the
    # bounded fallback, installed before spawn so no orphan window exists.
    tracker = _Tracker(os.getpid(), parent)
    def stop_tree(*_):
        # Include forks since the watcher's last wake before signalling.
        groups, pids = tracker.snapshot()
        _kill_owned_tree(os.getpid(), groups, pids)
    signal.signal(signal.SIGTERM, stop_tree)

    def parent_watch():
        while True:
            # Rescan before checking parent death: a child can double-fork and
            # reparent between two wakes. Parent exit itself wakes the kqueue.
            tracker.wait()
            if os.getppid() != parent:
                stop_tree()
                return

    # Start before opening the session or spawning a writer. Death in the tiny
    # Popen-to-registration interval is covered without a durable PID claim.
    threading.Thread(target=parent_watch, daemon=True).start()
    if os.getppid() != parent:
        return 1
    fd = None
    try:
        if lock_path:
            fd = os.open(lock_path, os.O_CREAT | os.O_RDWR, 0o600)
            deadline = time.monotonic() + 2
            while True:
                try:
                    fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)
                    break
                except BlockingIOError:
                    if time.monotonic() >= deadline:
                        raise RuntimeError('Pi previous writer is still stopping; retry after it exits')
                    time.sleep(.05)
        child = subprocess.Popen(argv, cwd=child_cwd or None,
                                 pass_fds=(fd,) if fd is not None else ())
        result = child.wait()
        # Strict short-lived callers must not leave a shell `&` descendant
        # behind after the foreground command returns.
        if os.environ.get('DESK_OWNED_STRICT_EXIT') == '1':
            groups, pids = tracker.snapshot()
            _kill_owned_descendants(os.getpid(), groups, pids)
        return result if result >= 0 else 128 - result
    except Exception as exc:
        print(f'Caroline native writer: {exc}', file=sys.stderr, flush=True)
        return 1
    finally:
        if fd is not None:
            os.close(fd)


if __name__ == '__main__':
    sys.exit(main())
