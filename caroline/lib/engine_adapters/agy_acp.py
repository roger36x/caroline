"""Bounded, local ACP v1 transport for Google's official CLI (never logs frames)."""
import json
import queue
import subprocess
import threading
import time


class AcpError(RuntimeError):
    pass


class AcpRemoteError(AcpError):
    def __init__(self, code):
        self.code = code if type(code) is int else None
        super().__init__('Antigravity 要求登录；请先打开官方 agy 完成 Google 登录'
                         if self.code == -32000 else 'Antigravity 拒绝了 ACP 请求')


class AcpConnection:
    MAX_FRAME = 32 * 1024 * 1024

    def __init__(self, proc):
        self.proc = proc
        self.frames = queue.Queue(8)
        self.closed = threading.Event()
        self.serial = 0
        threading.Thread(target=self._read, daemon=True).start()

    def _offer(self, value):
        while not self.closed.is_set():
            try:
                self.frames.put(value, timeout=.1)
                break
            except queue.Full:
                continue

    def _read(self):
        try:
            while not self.closed.is_set():
                raw = self.proc.stdout.readline(self.MAX_FRAME + 1)
                if not raw:
                    break
                if len(raw) > self.MAX_FRAME or not raw.endswith(b'\n'):
                    raise AcpError('Antigravity 的 ACP 数据帧不完整或超限')
                obj = json.loads(raw.decode('utf-8'))
                if not isinstance(obj, dict) or obj.get('jsonrpc') != '2.0':
                    raise AcpError('Antigravity 返回了无效的 ACP 数据帧')
                if 'method' in obj and (not isinstance(obj['method'], str) or
                        ('id' in obj and type(obj['id']) not in (int, str))):
                    raise AcpError('Antigravity 返回了无效的 ACP 调用')
                self._offer(obj)
        except (OSError, ValueError, AcpError):
            self._offer(AcpError('Antigravity 返回了无效或超限的 ACP 数据帧'))
        finally:
            self.proc.stdout.close()
            self._offer(None)

    def send(self, *, before_send=None, **frame):
        raw = (json.dumps({'jsonrpc': '2.0', **frame}, ensure_ascii=True) + '\n').encode('ascii')
        if len(raw) > self.MAX_FRAME:
            raise AcpError('Antigravity 的 ACP 请求超限')
        if before_send:
            before_send()
        # A wedged child can stop draining stdin before the response timer starts.
        timer = threading.Timer(10, self.proc.kill)
        timer.daemon = True
        timer.start()
        try:
            self.proc.stdin.write(raw)
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise AcpError('Antigravity 的 ACP 连接已断开') from None
        finally:
            timer.cancel()

    def exchange(self, method, params, *, timeout=20, on_frame=None, tick=None, before_send=None):
        self.serial += 1
        serial = self.serial
        self.send(id=serial, method=method, params=params, before_send=before_send)
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            if tick:
                tick()
            try:
                obj = self.frames.get(timeout=min(.1, max(0, deadline - time.monotonic())))
            except queue.Empty:
                continue
            if obj is None:
                raise AcpError('Antigravity 进程退出，未确认 ACP 请求结果')
            if isinstance(obj, AcpError):
                raise obj
            if 'method' in obj:
                if on_frame and on_frame(obj):
                    continue
                if 'id' in obj:
                    self.send(id=obj['id'], error={'code': -32601, 'message': 'Client capability not enabled'})
                continue
            if type(obj.get('id')) is not int or obj['id'] != serial:
                raise AcpError('Antigravity 返回了不匹配的 ACP 请求编号')
            if 'error' in obj:
                error = obj['error']
                raise AcpRemoteError(error.get('code') if isinstance(error, dict) else None)
            if isinstance(obj.get('result'), dict):
                return obj['result']
            raise AcpError('Antigravity 返回了无效的 ACP 请求结果')
        raise AcpError(f'Antigravity 未在限定时间内确认 {method} 请求')

    def close(self):
        self.closed.set()
        try:
            self.proc.kill()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=3)
        except (OSError, subprocess.TimeoutExpired):
            pass
        finally:
            # The reader owns stdout; close() on another thread could block on
            # its readline lock if a broken descendant still has the pipe open.
            if self.proc.stdin is not None:
                try:
                    self.proc.stdin.close()
                except OSError:
                    pass
