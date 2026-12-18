"""macOS process accounting for the isolated dispatch benchmark (not WebKit XPCs)."""
import ctypes as c
import json
import os
import time


class Usage(c.Structure):
    # Darwin sys/resource.h rusage_info_v2. The first 16 bytes are an opaque UUID.
    _fields_ = [('uuid', c.c_uint8 * 16)] + [
        (k, c.c_uint64) for k in ('user', 'system', 'idle', 'interrupt', 'pageins', 'wired',
                                  'resident', 'footprint', 'start', 'end', 'child_user', 'child_system',
                                  'child_idle', 'child_interrupt', 'child_pageins', 'child_elapsed',
                                  'disk_read', 'disk_write')]


def monitor(child, seconds, counts, wake, workload=None):
    lib = c.CDLL('/usr/lib/libSystem.B.dylib', use_errno=True)
    base = (c.c_uint32 * 2)()
    if lib.mach_timebase_info(c.byref(base)) or not base[1]:
        raise RuntimeError('mach_timebase_info unavailable')
    seconds_per_tick = base[0] / base[1] / 1e9
    pids = {'shell': child.pid, 'runtime': os.getpid()}

    def sample(pid):
        data = Usage()
        if lib.proc_pid_rusage(pid, 2, c.byref(data)):
            raise OSError(c.get_errno(), 'proc_pid_rusage failed')
        return data

    label = 'wake' if wake else 'timer'
    mode = 'load' if workload else 'idle'
    before = dict(counts)
    start = {name: sample(pid) for name, pid in pids.items()}
    peak = {name: u.resident for name, u in start.items()}
    began = time.monotonic()
    deadline = began + seconds
    n = 0
    print(label, mode, 'begin', seconds, flush=True)
    checkpoint = began
    while checkpoint < deadline:
        checkpoint = min(checkpoint + 60, deadline)
        while (left := checkpoint - time.monotonic()) > 0:
            if workload:
                workload(n)
                n += 1
            else:
                time.sleep(left)
        if child.poll() is not None:
            raise RuntimeError('isolated shell stopped')
        elapsed = time.monotonic() - began
        delta = {k: v - before.get(k, 0) for k, v in counts.copy().items()}
        report = {'elapsed_s': round(elapsed, 2), 'requests': delta, 'rounds': n}
        for name, pid in pids.items():
            a, b = start[name], sample(pid)
            if a.start != b.start:
                raise RuntimeError('process identity changed')
            peak[name] = max(peak[name], b.resident)
            report[name] = {
                'cpu_pct': round((b.user + b.system - a.user - a.system) * seconds_per_tick * 100 / elapsed, 4),
                'rss_mib': [round(x / 1048576, 2) for x in (a.resident, b.resident, peak[name])],
                'idle_wakeups': b.idle - a.idle, 'interrupt_wakeups': b.interrupt - a.interrupt}
        print(label, mode, json.dumps(report), flush=True)
        if elapsed >= 6:
            if wake and delta.get('wake', 0) < int(elapsed / 5):
                raise RuntimeError('wake heartbeat interrupted')
            if not wake and (delta.get('wake', 0) or delta.get('next', 0) < int(elapsed / 3)):
                raise RuntimeError('timer traffic missing or wrong mode')
            if wake and not workload and delta.get('next', 0):
                raise RuntimeError('unexpected empty claim in idle wake mode')
        if not workload and counts.get('result', 0):
            raise RuntimeError('unexpected work while idle')
    if workload and delta.get('result', 0) != n * 3:
        raise RuntimeError('load receipt count mismatch')
