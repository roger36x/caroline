"""Restricted LAN listener that follows address changes inside one fixed network.

The allowed source network is fixed when the backend starts. When the listening
address stops belonging to this machine (for example after DHCP hands out a new
lease), the listener moves to an address this machine owns in that same network.
A different network never reopens the entry: the user must reconfigure and
restart, so the trusted range cannot widen without confirmation.
"""
import ipaddress
import socket
import threading

CHECK_SECONDS = 30


def owns(ip):
    """A UDP bind proves ownership without connecting, listening or sending data."""
    try:
        with socket.socket(socket.AF_INET, socket.SOCK_DGRAM) as probe:
            probe.bind((str(ip), 0))
        return True
    except OSError:
        return False


class LanListener:
    def __init__(self, interface, port, make_server, *, on_change=None, log=None,
                 persist=None, candidates=None, owns_address=owns):
        self.network = interface.network
        self.port = port
        self._wanted = interface
        self._make = make_server
        self._on_change = on_change or (lambda listener: None)
        self._log = log or (lambda message: None)
        self._persist = persist
        self._candidates = candidates
        self._owns = owns_address
        self._lock = threading.Lock()
        self._stop = threading.Event()
        self.server = None
        self.interface = None      # IPv4Interface actually bound, or None.
        self.error = ''            # '' | 'bind_failed' | 'address_lost' | 'no_address'
        self.errno = None
        self.followed_from = ''    # Original address when the listener moved.

    @property
    def address(self):
        return str(self.interface.ip) if self.server is not None else ''

    @property
    def active_interface(self):
        return str(self.interface) if self.server is not None else ''

    def state(self):
        return {'error': self.error, 'followed_from': self.followed_from}

    def start(self):
        """Bind once; a stale configured address follows at once within the network."""
        if not self.check():
            self._on_change(self)   # Publish the failure state to the handlers.

    def watch(self, interval=CHECK_SECONDS):
        def loop():
            while not self._stop.wait(interval):
                try:
                    self.check()
                except Exception as exc:  # The watcher must outlive one bad probe.
                    self._log(f'局域网地址检查失败:{type(exc).__name__}')
        threading.Thread(target=loop, daemon=True, name='desk-lan-watch').start()

    def _bind_locked(self, interface):
        try:
            server = self._make((str(interface.ip), self.port))
        except OSError as exc:
            if (self.error, self.errno) != ('bind_failed', exc.errno):
                self._log(f'局域网监听失败(errno={exc.errno})；本机入口可用，局域网未开放')
            self.error, self.errno = 'bind_failed', exc.errno
            return False
        threading.Thread(target=server.serve_forever, daemon=True, name='desk-lan-http').start()
        self.server, self.interface = server, interface
        self.error, self.errno = '', None
        self._log(f'局域网 http://{interface.ip}:{self.port}/ [访问令牌已启用]')
        return True

    def _replacement(self):
        """The configured address if still owned, else an owned address in the same network."""
        if self._owns(self._wanted.ip):
            return self._wanted
        if self._candidates is None:
            return None
        found, error = self._candidates()
        if error:
            return None
        same = []
        for value in found:
            try:
                candidate = ipaddress.IPv4Interface(value)
            except ValueError:
                continue
            if candidate.network == self.network and self._owns(candidate.ip):
                same.append(candidate)
        return min(same, key=lambda item: int(item.ip)) if same else None

    def check(self):
        """Rebind when the address was lost; returns True when a listener was bound."""
        old = moved = None
        bound = False
        with self._lock:
            if self._stop.is_set():
                return False
            before = self.error
            if self.server is not None and self._owns(self.interface.ip):
                # Still owned, or the address came back and the kept socket serves again.
                self.error, self.errno = '', None
            else:
                target = self._replacement()
                if target is None:
                    self.error = 'address_lost' if self.server is not None else 'no_address'
                    self.errno = None
                    if self.error != before:   # Log transitions, not every poll.
                        self._log(f'局域网地址 {self._wanted.ip} 已不属于本机，网段 {self.network} '
                                  '内也没有本机地址；局域网入口暂停，地址恢复后自动重新监听')
                else:
                    previous = self.interface if self.server is not None else self._wanted
                    old, self.server = self.server, None
                    bound = self._bind_locked(target)
                    if not bound:
                        self.server, old = old, None
                    elif target != self._wanted:
                        moved = (previous, target)
                        self.followed_from = self.followed_from or str(self._wanted)
                        self._wanted = target
            changed = bound or self.error != before
        if changed:
            self._on_change(self)
        if old is not None:
            old.shutdown()
            old.server_close()
        if moved:
            self._log(f'局域网地址已从 {moved[0].ip} 更新为 {moved[1].ip}，来源网段 {self.network} 不变')
            if self._persist is not None:
                try:
                    self._persist(*moved)
                except Exception as exc:
                    self._log(f'局域网新地址未写入配置:{type(exc).__name__}；重启后会再次自动查找')
        return bound

    def close(self):
        self._stop.set()
        with self._lock:
            server, self.server = self.server, None
        if server is not None:
            server.shutdown()
            server.server_close()
