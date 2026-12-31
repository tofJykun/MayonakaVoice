"""Windows soft scheduling preference for a hybrid CPU, local to this process."""
import ctypes as c
import os
import struct
import sys


def _select(data, mask):
    """One logical CPU per fast physical core. Refuse unfamiliar topologies."""
    records = []
    offset = 0
    while offset < len(data):
        if len(data) - offset < 8:
            return ()
        size, kind = struct.unpack_from("<II", data, offset)
        if not 8 <= size <= len(data) - offset:
            return ()
        if kind == 0:  # CpuSetInformation, SYSTEM_CPU_SET_INFORMATION
            if size < 20:
                return ()
            ident, group, logical, core, cache, node, rank, flags = struct.unpack_from(
                "<IH6B", data, offset + 8)
            # Leave NUMA, reservations, real-time sets and custom masks to Windows.
            # Parked siblings are eligible for un-parking under normal power policy.
            if group or node or logical >= 64 or flags & 0x0E or not (mask & (1 << logical)):
                return ()
            records.append((rank, core, logical, ident))
        offset += size
    ranks = {r[0] for r in records}
    if len(ranks) != 2 or len(records) != mask.bit_count():
        return ()
    if len({r[2] for r in records}) != len(records) or len({r[3] for r in records}) != len(records):
        return ()
    fastest = max(ranks)
    selected = {}
    for rank, core, _, ident in sorted(records):
        if rank == fastest:
            selected.setdefault(core, ident)
    return tuple(selected.values()) if len(selected) >= 6 else ()


def prefer_fast_cores(*, limited=False):
    """Soft CPU sets keep inference workers off sibling/E cores on 6P+ hybrids.

    Never adjust affinity, priority or power settings. Existing choices take
    precedence. Unsupported hosts and API failures keep Windows' defaults.
    """
    if sys.platform != "win32" or not 16 <= (os.cpu_count() or 0) <= 64:
        return 0
    try:
        k = c.WinDLL("kernel32", use_last_error=True)
        p, u, z = c.c_void_p, c.c_uint32, c.c_size_t

        def api(name, *arguments):
            f = getattr(k, name)
            f.argtypes, f.restype = arguments, c.c_int
            return f

        process = p(-1)  # GetCurrentProcess pseudo-handle, never an external PID.
        allowed, system = z(), z()
        masks = api("GetProcessAffinityMask", p, c.POINTER(z), c.POINTER(z))
        if not masks(process, c.byref(allowed), c.byref(system)) or allowed.value != system.value:
            return 0
        size = u()
        assigned = api("GetProcessDefaultCpuSets", p, c.POINTER(u), u, c.POINTER(u))
        if not assigned(process, None, 0, c.byref(size)) or size.value:
            return 0
        sets = api("GetSystemCpuSetInformation", p, u, c.POINTER(u), p, u)
        sets(None, 0, c.byref(size), process, 0)
        if not 0 < size.value <= 65536:
            return 0
        raw = c.create_string_buffer(size.value)
        if not sets(raw, len(raw), c.byref(size), process, 0) or size.value > len(raw):
            return 0
        ids = _select(raw.raw[:size.value], allowed.value)
        if not ids:
            return 0
        # On a supported hybrid in game mode, avoid scheduling this process
        # across every fast core. This remains a soft preference, never a mask.
        if limited:
            ids = ids[-4:]
        choose = api("SetProcessDefaultCpuSets", p, c.POINTER(u), u)
        return len(ids) if choose(process, (u * len(ids))(*ids), len(ids)) else 0
    except (AttributeError, OSError, ValueError, OverflowError):
        return 0
