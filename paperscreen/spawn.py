"""Spawning utilities for the detached daemon process.

Uses subprocess.Popen with detached flags so the daemon owns its
own console-less session and survives the caller exiting.
"""

from __future__ import annotations

import os
import subprocess
import sys

from . import config, winlib

IS_WINDOWS = sys.platform == "win32"


def _pid_path() -> str:
    return os.path.join(config.config_dir(), "daemon.pid")


def start_detached(module_args: list) -> int:
    """Start daemon detached across Windows or POSIX (Linux/macOS). Returns pid, 0 on fail."""
    pkg_root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    env = dict(os.environ)
    env["PYTHONPATH"] = pkg_root + (os.pathsep + env["PYTHONPATH"] if "PYTHONPATH" in env else "")

    if sys.platform != "win32":
        cmdline = [sys.executable, "-m", *module_args]
        try:
            p = subprocess.Popen(
                cmdline,
                cwd=pkg_root,
                env=env,
                start_new_session=True,
                stdin=subprocess.DEVNULL,
                stdout=subprocess.DEVNULL,
                stderr=subprocess.DEVNULL,
                close_fds=True,
            )
            return p.pid
        except Exception:
            return 0

    if getattr(sys, "frozen", False):
        cmdline = [sys.executable, *module_args]
        cwd = os.path.dirname(sys.executable)
    else:
        pythonw = os.path.join(os.path.dirname(sys.executable), "pythonw.exe")
        exe = pythonw if os.path.isfile(pythonw) else sys.executable
        cmdline = [exe, "-m", *module_args]
        cwd = pkg_root

    CREATE_NEW_PROCESS_GROUP = 0x00000200
    CREATE_NO_WINDOW = 0x08000000

    si = subprocess.STARTUPINFO()
    si.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    si.wShowWindow = 0  # SW_HIDE

    try:
        p = subprocess.Popen(
            cmdline,
            cwd=cwd,
            env=env,
            creationflags=CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP,
            startupinfo=si,
            stdin=subprocess.DEVNULL,
            stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,
            close_fds=True,
        )
        return p.pid
    except Exception:
        return 0


DAEMON_MUTEX_NAME = "Local\\PaperScreenDaemonSingleInstanceMutex"


def is_daemon_running() -> bool:
    """Check if the PaperScreen daemon is running (Win32 Named Mutex or POSIX PID lock)."""
    if sys.platform != "win32" or not winlib.IS_WINDOWS:
        pid_file = _pid_path()
        if not os.path.isfile(pid_file):
            return False
        try:
            with open(pid_file, "r", encoding="utf-8") as f:
                pid = int(f.read().strip())
            return is_alive(pid)
        except Exception:
            return False
    k32 = winlib.kernel32()
    SYNCHRONIZE = 0x00100000
    h = k32.OpenMutexW(SYNCHRONIZE, False, DAEMON_MUTEX_NAME)
    if h:
        k32.CloseHandle(h)
        return True
    return False


def is_alive(pid: int) -> bool:
    if not pid or pid <= 0:
        return False
    if sys.platform != "win32" or not winlib.IS_WINDOWS:
        try:
            os.kill(int(pid), 0)
            return True
        except OSError:
            return False
    import ctypes
    from ctypes import wintypes
    k32 = winlib.kernel32()
    PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
    STILL_ACTIVE = 259
    h = k32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
    if not h:
        return False
    try:
        code = wintypes.DWORD()
        if k32.GetExitCodeProcess(h, ctypes.byref(code)):
            if code.value != STILL_ACTIVE:
                return False
            # Validate process executable to ensure unrelated PIDs are not misidentified
            buf = (wintypes.WCHAR * 1024)()
            size = wintypes.DWORD(1024)
            if hasattr(k32, "QueryFullProcessImageNameW"):
                if k32.QueryFullProcessImageNameW(h, 0, buf, ctypes.byref(size)):
                    exe_name = buf.value.lower()
                    if not any(k in exe_name for k in ("python", "paperscreen")):
                        return False
            return True
        return False
    finally:
        k32.CloseHandle(h)


__all__ = [
    "start_detached",
    "is_daemon_running",
    "is_alive",
]

