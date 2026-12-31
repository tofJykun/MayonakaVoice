"""Ordinary first run with no command-line switches. Inspect only a fresh test binary's own windows."""

from pathlib import Path
from ctypes import wintypes as wt
import ctypes as c
import json
import os
import subprocess
import sys
import tempfile
import time
import psutil

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from tools.check_portable import (
    simulate,
    isolate,
    WORK,
    STAGE,
    ROOT,
    vp,
    cleanup_desktop_profile,
    check_test_space,
)
from tools.evidence import save
from dot.runtime import available_commit_mib, available_physical_mib

user = c.WinDLL("user32", use_last_error=True)
kernel = c.WinDLL("kernel32", use_last_error=True)
callback = c.WINFUNCTYPE(wt.BOOL, wt.HWND, wt.LPARAM)


def api(d, name, ret, *args):
    f = getattr(d, name)
    f.restype = ret
    f.argtypes = args
    return f


image_name = api(
    kernel,
    "QueryFullProcessImageNameW",
    wt.BOOL,
    wt.HANDLE,
    wt.DWORD,
    wt.LPWSTR,
    c.POINTER(wt.DWORD),
)
proc_open = api(kernel, "OpenProcess", wt.HANDLE, wt.DWORD, wt.BOOL, wt.DWORD)
proc_close = api(kernel, "CloseHandle", wt.BOOL, wt.HANDLE)
pid_for = api(user, "GetWindowThreadProcessId", wt.DWORD, wt.HWND, c.POINTER(wt.DWORD))
enum = api(user, "EnumWindows", wt.BOOL, callback, wt.LPARAM)
caption = api(user, "GetWindowTextW", c.c_int, wt.HWND, wt.LPWSTR, c.c_int)
send = api(user, "PostMessageW", wt.BOOL, wt.HWND, wt.UINT, wt.WPARAM, wt.LPARAM)


def ours(hwnd, exe):
    pid = wt.DWORD()
    pid_for(hwnd, c.byref(pid))
    handle = proc_open(0x1000, False, pid)
    if not handle:
        return False
    try:
        path = c.create_unicode_buffer(2048)
        size = wt.DWORD(len(path))
        return image_name(handle, 0, path, c.byref(size)) and os.path.normcase(
            path.value
        ) == os.path.normcase(str(exe))
    finally:
        proc_close(handle)


def windows(exe):
    titles = {}

    @callback
    def visit(hwnd, arg):
        if ours(hwnd, exe):
            label = c.create_unicode_buffer(120)
            if caption(hwnd, label, len(label)):
                if label.value.startswith("MayonakaVoice  ·  "):
                    titles["app"] = hwnd
                if label.value in ("安装与登录", "Setup & sign-in"):
                    titles["setup"] = hwnd
        return True

    enum(visit, 0)
    return titles


def close_window(hwnd, exe):
    if not ours(hwnd, exe) or not send(hwnd, 16, 0, 0):
        raise OSError("Window no longer belongs to the isolated test.")


def sample(proc, exe):
    first = psutil.Process(proc.pid)
    procs = [first, *first.children(recursive=True)]
    rss = private = cpu = 0
    n = 0
    for p in procs:
        try:
            if os.path.normcase(p.exe()) != os.path.normcase(str(exe)):
                continue
            st = p.cpu_times()
            mem = p.memory_info()
            rss += mem.rss
            private += mem.private
            cpu += st.user + st.system
            n += 1
        except (psutil.NoSuchProcess, psutil.AccessDenied):
            continue
    return dict(
        rss_mib=round(rss / 2**20, 1),
        private_mib=round(private / 2**20, 1),
        cpu_seconds=round(cpu, 4),
        count=n,
    )


def go(base):
    root = base / "新用户 路径" / "MayonakaVoice"
    simulate(root, False, False)
    env = isolate(base / "PrivateProfile")
    env["QT_QPA_PLATFORM"] = "windows"
    exe = (root / "MayonakaVoice.exe").resolve()
    assert exe.is_relative_to(base.resolve()) and not (root / "data").exists()
    check_test_space(base)
    if available_commit_mib() < 3860 or available_physical_mib() < 1250:
        raise MemoryError("Wait for the next memory window")
    startup = subprocess.STARTUPINFO()
    startup.dwFlags = subprocess.STARTF_USESHOWWINDOW
    startup.wShowWindow = 0
    t = time.perf_counter()

    def elapsed():
        return round(1000 * (time.perf_counter() - t))

    proc = subprocess.Popen(
        [str(exe)], cwd=root, env=env, stdin=subprocess.DEVNULL, startupinfo=startup
    )
    result = {
        "exe_sha256": vp.checksum(exe),
        "manifest_sha256": vp.checksum(STAGE / "portable.json"),
        "cli_flags": [],
        "fresh_profile": True,
        "launch": False,
        "setup": False,
        "normal_exit": False,
    }
    print("Starting ordinary first-run window", flush=True)
    try:
        while proc.poll() is None and elapsed() < 75000:
            w = windows(exe)
            for k in w:
                result.setdefault(k + "_ms", elapsed())
            if "app" in w and "setup" in w:
                break
            time.sleep(0.18)
        else:
            raise RuntimeError(
                ("Expected main and first-run windows", proc.poll(), result)
            )
        result.update(launch=True, setup=True)
        time.sleep(2)
        close_window(w["setup"], exe)
        for _ in range(90):
            w = windows(exe)
            if "app" in w and "setup" not in w:
                break
            time.sleep(0.1)
        assert "app" in w
        # Let the speech engine and the initial account check settle first.
        time.sleep(20)
        measurements = []
        for _ in range(12):
            measurements.append((elapsed(), sample(proc, exe)))
            time.sleep(1)
        a, b = measurements[0], measurements[-1]
        pct = 100000 * (b[1]["cpu_seconds"] - a[1]["cpu_seconds"]) / (b[0] - a[0])
        assert all(entry["count"] == 1 for _, entry in measurements)
        loaded = {Path(m.path).resolve() for m in psutil.Process(proc.pid).memory_maps()
                  if m.path.lower().endswith((".dll",".pyd")) and not m.path.startswith("[")}
        expected = (root / "AppRuntime/PySide6/Qt6Widgets.dll").resolve()
        assert expected in loaded and not any(p.name.startswith("_MEI")
                                              for p in (base / "PrivateProfile/Temp").iterdir())
        result.update(qt_from_app_runtime=True, no_extraction_directory=True, processes=1)
        result.update(
            idle_samples=measurements,
            idle_cpu_one_core_percent=round(pct, 3),
            idle_cpu_system_percent=round(pct / psutil.cpu_count(), 3),
            idle_private_mib=b[1]["private_mib"],
            idle_rss_mib=b[1]["rss_mib"],
        )
        close_window(w["app"], exe)
        code = proc.wait(timeout=45)
        saved = root / "data/settings.json"
        settings = json.loads(saved.read_text(encoding="utf-8-sig"))
        assert (
            code == 0
            and not settings.get("last_thread")
            and not settings.get("fast_tier")
            and settings.get("adaptive_memory") is False
            and settings.get("phrase_flow") is False
            and settings.get("reserve_gpu") is False
            and settings.get("font_family") == ""
            and settings.get("silence_ms") == 0
            and settings.get("wake_match") == "phonetic"
            and settings.get("proactive") is True
            and type(settings.get("app_wait_seconds")) is int and settings["app_wait_seconds"] == 0
        )
        result.update(
            normal_exit=True,
            exit_code=code,
            total_ms=elapsed(),
            saved_settings=True,
            empty_thread=True,
            fast_default=False,
            adaptive_memory_default=settings["adaptive_memory"],
            phrase_flow_default=settings["phrase_flow"],
            app_wait_seconds_default=settings["app_wait_seconds"],
            reserve_gpu_default=settings["reserve_gpu"],
            system_font_default=settings["font_family"] == "",
            silence_ms_default=settings["silence_ms"],
            wake_match_default=settings["wake_match"],
            proactive_default=settings["proactive"],
        )
    finally:
        if proc.poll() is None:
            for k, h in sorted(windows(exe).items(), reverse=True):
                close_window(h, exe)
            proc.wait(timeout=45)
        save(ROOT / "reports/first-run.json", result)
    print({k: v for k, v in result.items() if k != "idle_samples"}, flush=True)


if __name__ == "__main__":
    base = Path(tempfile.mkdtemp(prefix="mv-first-", dir=WORK)).resolve()
    if base.parent != WORK.resolve() or not base.name.startswith("mv-first-"):
        raise ValueError(base)
    try:
        go(base)
    finally:
        cleanup_desktop_profile(base)
