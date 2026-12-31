"""Check Windows IPC before starting a Qt WebEngine *test* renderer.

Chromium aborts the process in native code when it cannot create its first
named pipe. A Python exception handler around setHtml cannot catch that.
The desktop client has no WebEngine dependency.
"""
from __future__ import annotations

from contextlib import closing
import sys


def check_pipe():
    # multiprocessing uses a private, randomly named Windows duplex pipe.
    # Neither end is inherited or shared with another process.
    from multiprocessing import Pipe
    reader, writer = Pipe(duplex=True)
    with closing(reader), closing(writer):
        writer.send_bytes(b"mv")
        if not reader.poll(1) or reader.recv_bytes(2) != b"mv":
            raise OSError("Local IPC did not return the probe")


def require_renderer():
    if sys.platform != "win32":
        return
    try:
        check_pipe()
    except OSError as exc:
        print(
            f"网页测试未启动。当前环境无法创建本机命名管道（{exc}）。"
            "请在支持本机管道的普通 Windows 环境执行。"
            "\nWeb preview test stopped before opening Qt WebEngine. "
            "Local named pipes must be available in the test environment.",
            file=sys.stderr,
        )
        raise SystemExit(3) from None
