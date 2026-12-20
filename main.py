"""網路設定快速切換工具。

執行：
    python main.py

沒有系統管理員權限時，程式會透過 UAC 重新啟動。
只想預覽介面、不修改網卡時，可加 --no-elevate。
打包說明見 build.ps1。
"""

from __future__ import annotations

import sys


def main() -> int:
    if sys.platform != "win32":
        sys.stderr.write("此工具僅支援 Windows 10 / Windows 11。\n")
        return 1

    from nettool.admin import ensure_admin
    from nettool.applog import get_logger

    log = get_logger()
    try:
        ensure_admin()
        from nettool.ui_qt import run_app

        run_app()
        return 0
    except SystemExit:
        raise
    except Exception as exc:
        log.exception("startup failed")
        try:
            import ctypes

            ctypes.windll.user32.MessageBoxW(None, f"程式無法啟動。\n{exc}", "網路設定快速切換", 0x00001010)
        except OSError:
            sys.stderr.write(f"程式無法啟動：{exc}\n")
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
