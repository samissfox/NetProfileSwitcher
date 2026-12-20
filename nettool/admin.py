"""啟動時檢查系統管理員權限，不足就透過 UAC 重新啟動。"""

from __future__ import annotations

import ctypes
import os
import subprocess
import sys

ERROR_CANCELLED = 1223


def is_admin() -> bool:
    try:
        return ctypes.windll.shell32.IsUserAnAdmin() != 0
    except OSError:
        return False


def _skip_elevation() -> bool:
    if os.environ.get("NETTOOL_NO_ELEVATE") == "1":
        return True
    return "--no-elevate" in sys.argv


def ensure_admin() -> None:
    """沒有管理員權限時，用 runas 重開自己，然後結束這個程序。"""
    if _skip_elevation() or is_admin():
        return

    if getattr(sys, "frozen", False):
        executable = sys.executable
        arguments = subprocess.list2cmdline(sys.argv[1:])
    else:
        executable = sys.executable
        script = os.path.abspath(sys.argv[0])
        arguments = subprocess.list2cmdline([script, *sys.argv[1:]])

    shell_execute = ctypes.windll.shell32.ShellExecuteW
    shell_execute.argtypes = [
        ctypes.c_void_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_wchar_p,
        ctypes.c_int,
    ]
    shell_execute.restype = ctypes.c_void_p
    result = shell_execute(None, "runas", executable, arguments or None, os.getcwd(), 1)
    code = int(result or 0)
    if code <= 32 or code == ERROR_CANCELLED:
        ctypes.windll.user32.MessageBoxW(
            None,
            "需要系統管理員權限才能修改網卡設定。\n請在 UAC 提示按「是」，或以系統管理員身分重新執行。",
            "網路設定快速切換",
            0x00001010,
        )
    raise SystemExit(0)
