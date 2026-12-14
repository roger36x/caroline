"""Exact process birth time on Darwin, readable for every process the user can see.

proc_pidinfo(PROC_PIDTBSDINFO) returns EPERM when the target's effective uid differs
from the caller's, so a setuid descendant such as /bin/ps or /usr/bin/top looks like a
live process without an identity. sysctl(KERN_PROC_PID) has no such restriction and
reports the same kernel start time, which keeps previously persisted tokens valid.
"""
import ctypes

_CTL_KERN, _KERN_PROC, _KERN_PROC_PID = 1, 14, 1
_KINFO_PROC_SIZE = 648  # sizeof(struct kinfo_proc) on 64-bit Darwin
_P_FLAG_OFFSET, _P_PID_OFFSET = 32, 40
_P_WEXIT = 0x2000  # set from the start of exit, including zombies


def darwin_birth(pid):
    """Return (seconds, microseconds); None if the process is gone, exiting or unreadable."""
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        mib = (ctypes.c_int * 4)(_CTL_KERN, _KERN_PROC, _KERN_PROC_PID, pid)
        raw = ctypes.create_string_buffer(_KINFO_PROC_SIZE)
        size = ctypes.c_size_t(_KINFO_PROC_SIZE)
        if libc.sysctl(mib, 4, raw, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
            return None
    except (OSError, AttributeError, ValueError):
        return None
    if size.value != _KINFO_PROC_SIZE:  # 0 means no such process
        return None
    data = raw.raw
    if (int.from_bytes(data[_P_PID_OFFSET:_P_PID_OFFSET + 4], "little") != pid
            or int.from_bytes(data[_P_FLAG_OFFSET:_P_FLAG_OFFSET + 4], "little") & _P_WEXIT):
        return None
    return (int.from_bytes(data[0:8], "little"), int.from_bytes(data[8:12], "little"))


_E_PPID_OFFSET, _E_PGID_OFFSET = 560, 564  # kp_eproc.e_ppid / e_pgid


def darwin_parent_group(pid):
    """Return (ppid, pgid) from the kernel; works for zombies and setuid processes.

    os.getpgid() fails with ESRCH on an unreaped zombie, yet that zombie's group is
    exactly what still holds a double-forked daemon. None if the process is gone.
    """
    if not isinstance(pid, int) or pid <= 0:
        return None
    try:
        libc = ctypes.CDLL("/usr/lib/libSystem.B.dylib", use_errno=True)
        mib = (ctypes.c_int * 4)(_CTL_KERN, _KERN_PROC, _KERN_PROC_PID, pid)
        raw = ctypes.create_string_buffer(_KINFO_PROC_SIZE)
        size = ctypes.c_size_t(_KINFO_PROC_SIZE)
        if libc.sysctl(mib, 4, raw, ctypes.byref(size), None, ctypes.c_size_t(0)) != 0:
            return None
    except (OSError, AttributeError, ValueError):
        return None
    data = raw.raw
    if size.value != _KINFO_PROC_SIZE or int.from_bytes(data[_P_PID_OFFSET:_P_PID_OFFSET + 4], "little") != pid:
        return None
    return (int.from_bytes(data[_E_PPID_OFFSET:_E_PPID_OFFSET + 4], "little"),
            int.from_bytes(data[_E_PGID_OFFSET:_E_PGID_OFFSET + 4], "little"))
