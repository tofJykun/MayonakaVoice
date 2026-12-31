"""Capture only the user-selected Windows application and its child processes."""
from __future__ import annotations

import ctypes as c
from ctypes import wintypes as w
from dataclasses import dataclass
import os
from pathlib import Path
import sys
import threading
from time import perf_counter
from types import SimpleNamespace

import numpy as np

PREFIX = "app|"
RATE = 48000
MIN_BUILD = 20348
CLOSED = ("应用已退出或已重新启动，请在声音设置中重新选择。"
          " / The app closed or restarted. Select it again in Audio settings.")
OLD = ("应用收音需要 Windows 11 或内部版本 20348 以上。"
       " / App capture requires Windows build 20348 or newer.")


@dataclass(frozen=True)
class Target:
    pid: int
    born: int
    exe: str

    @property
    def key(self):
        return f"{PREFIX}{self.pid}|{self.born}|{self.exe}"

    @property
    def label(self):
        return f"{self.exe}  ·  PID {self.pid}"

    @classmethod
    def parse(cls, key):
        try:
            tag, raw_pid, raw_born, exe = key.split("|")
            pid, born = int(raw_pid), int(raw_born)
            if (tag != "app" or not 0 < pid < 2**32 or not 0 < born < 2**64
                    or not exe or any(x in exe for x in ("/", "\\", "\0", "\n", "\r"))):
                raise ValueError
            return cls(pid, born, exe)
        except (AttributeError, ValueError, TypeError):
            raise RuntimeError(CLOSED) from None


def supported():
    return sys.platform == "win32" and sys.getwindowsversion().build >= MIN_BUILD


def identity(pid):
    """Get a process identity without reading window titles, command lines or application data."""
    if not supported() or not 0 < pid < 2**32 or pid == os.getpid():
        return None
    kernel = c.WinDLL("kernel32")
    kernel.OpenProcess.argtypes = [w.DWORD, w.BOOL, w.DWORD]
    kernel.OpenProcess.restype = w.HANDLE
    handle = kernel.OpenProcess(0x1000, False, pid)  # QUERY_LIMITED_INFORMATION
    if not handle:
        return None
    handle = w.HANDLE(handle)
    try:
        size = w.DWORD(32768)
        path = c.create_unicode_buffer(size.value)
        if not kernel.QueryFullProcessImageNameW(handle, 0, path, c.byref(size)):
            return None
        times = [c.c_ulonglong() for _ in range(4)]
        if not kernel.GetProcessTimes(handle, *(c.byref(t) for t in times)):
            return None
        return Target(pid, times[0].value, Path(path.value).name)
    finally:
        kernel.CloseHandle(handle)


def applications():
    """List visible applications once when requested. Chrome's main window owns its tree."""
    if not supported():
        return []
    user = c.WinDLL("user32")
    pids = set()

    @c.WINFUNCTYPE(w.BOOL, w.HWND, w.LPARAM)
    def collect(hwnd, _):
        handle = w.HWND(hwnd)
        if user.IsWindowVisible(handle) and user.GetWindowTextLengthW(handle):
            pid = w.DWORD()
            user.GetWindowThreadProcessId(handle, c.byref(pid))
            if pid.value and pid.value != os.getpid():
                pids.add(pid.value)
        return True

    user.EnumWindows(collect, 0)
    targets = (identity(pid) for pid in pids)
    return sorted((t for t in targets if t), key=lambda t: (t.exe.casefold(), t.pid))


def _load():
    if not supported():
        raise RuntimeError(OLD)
    if hasattr(sys, "_MEIPASS"):
        path = Path(sys._MEIPASS) / "native" / "MayonakaAudio.dll"
    else:
        path = Path(__file__).resolve().parents[1] / ".work/native/MayonakaAudio.dll"
    try:
        lib = c.WinDLL(str(path))
    except OSError as exc:
        raise RuntimeError("缺少应用收音组件，请重新安装。 / Reinstall the application capture component.") from exc
    lib.mv_open.argtypes = [w.DWORD, c.c_ulonglong, c.POINTER(c.c_void_p), c.POINTER(w.DWORD)]
    lib.mv_read.argtypes = [c.c_void_p, c.c_void_p, w.UINT, c.POINTER(w.UINT), c.POINTER(w.DWORD)]
    lib.mv_close.argtypes = [c.c_void_p]
    for name in ("mv_open", "mv_read", "mv_close"):
        getattr(lib, name).restype = c.c_long
    return lib


def _check(hr, stage="read"):
    if hr < 0:
        code = hr & 0xFFFFFFFF
        if code in (0x8007042B, 0x80070057, 0x80070006):
            raise RuntimeError(CLOSED)
        raise RuntimeError(f"未能连接应用声音 / Windows app audio failed ({stage}, 0x{code:08X})")


class ProcessStream:
    """A PortAudio-compatible input lifecycle, backed solely by process loopback."""
    latency = .010

    def __init__(self, device, callback):
        self.device = device
        self.callback = callback
        self._stop = threading.Event()
        self._ready = threading.Event()
        self._thread = threading.Thread(target=self._run, name="App audio", daemon=True)
        self.error = ""
        self.active = False

    def start(self):
        self._thread.start()
        if not self._ready.wait(7):
            self._stop.set()
            raise RuntimeError("应用收音连接超时 / App audio timed out.")
        if self.error or not self.active:
            raise RuntimeError(self.error or CLOSED)
        return self

    def abort(self, ignore_errors=False):
        self._stop.set()

    def close(self, ignore_errors=False):
        self._stop.set()
        if self._thread.is_alive():
            self._thread.join(.5)

    def _run(self):
        handle = c.c_void_p()
        lib = None
        try:
            target = Target.parse(self.device.key)
            if not supported():
                raise RuntimeError(OLD)
            if identity(target.pid) != target:
                raise RuntimeError(CLOSED)
            lib = _load()
            stage = w.DWORD()
            hr = lib.mv_open(target.pid, target.born, c.byref(handle), c.byref(stage))
            _check(hr, ("COM", "process", "marshal", "activate", "result", "format",
                        "capture", "event", "start")[stage.value])
            buf = np.empty((RATE // 2, 2), dtype=np.int16)
            samples = np.empty_like(buf, dtype=np.float32)
            count, flags = w.UINT(), w.DWORD()
            addr = buf.ctypes.data
            status = SimpleNamespace(input_overflow=False)
            times = SimpleNamespace(currentTime=0., inputBufferAdcTime=0.)
            self.active = True
            self._ready.set()
            last = perf_counter()
            first = True
            while not self._stop.is_set():
                _check(lib.mv_read(handle, addr, len(buf), c.byref(count), c.byref(flags)))
                if self._stop.is_set():
                    break
                now = perf_counter()
                n = count.value
                # App silence can produce no packets at all. Feed elapsed silence
                # to the endpoint detector only when the event queue is empty.
                if not n:
                    if now-last < .035:
                        continue
                    n = min(len(samples), round((now-last)*RATE))
                    samples[:n].fill(0.)
                else:
                    np.multiply(buf[:n], 1./32768., out=samples[:n], dtype=np.float32)
                status.input_overflow = not first and bool(flags.value & 1)
                times.currentTime = now
                times.inputBufferAdcTime = now - n/RATE
                self.callback(self.device, samples[:n], n, times, status)
                first = False
                last = now
        except Exception as exc:
            self.error = str(exc)
        finally:
            self.active = False
            self._ready.set()
            if handle.value and lib:
                lib.mv_close(handle)
