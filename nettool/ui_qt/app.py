# -*- coding: utf-8 -*-
"""
run_app() — PySide6 主程式進入點。

後端選擇順序：
  1. run_app(backend=…) 明確傳入
  2. 命令列帶 --mock 或環境變數 NETTOOL_UI_MOCK=1 → MockBackend（假資料）
  3. nettool/ui_qt/real_backend.py 裡的 create_backend()
  4. 找不到 real_backend.py → MockBackend，並在標題列顯示「DEMO」
"""
from __future__ import annotations

import os
import sys
from typing import Optional

APP_VERSION = "4.00"
APP_AUTHOR = "魏栗子"


def _pick_backend(argv):
    from .mock_backend import MockBackend
    if "--mock" in argv or os.environ.get("NETTOOL_UI_MOCK") == "1":
        return MockBackend(), True
    try:
        from .real_backend import create_backend   # 真實 Windows 網路後端轉接層
    except ImportError as e:
        if getattr(e, "name", "") and not e.name.endswith("real_backend"):
            raise                                    # real_backend.py 存在但內部 import 錯誤 → 直接報錯
        return MockBackend(), True
    return create_backend(), False


def run_app(backend=None, *, version: Optional[str] = None, argv: Optional[list] = None) -> int:
    from PySide6.QtCore import Qt
    from PySide6.QtGui import QGuiApplication
    from PySide6.QtWidgets import QApplication

    from .main_window import MainWindow
    from .theme import app_font, qss

    try:
        from nettool.oui import reload_custom_oui
        reload_custom_oui()
    except Exception:
        pass

    argv = list(sys.argv if argv is None else argv)
    if sys.platform == "win32":
        try:  # 讓工作列使用自己的圖示（而不是 python.exe）
            import ctypes
            ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID("nettool.quickswitch")
        except Exception:
            pass
    QGuiApplication.setHighDpiScaleFactorRoundingPolicy(
        Qt.HighDpiScaleFactorRoundingPolicy.PassThrough)
    app = QApplication.instance() or QApplication(argv)
    app.setApplicationName("網路設定快速切換")
    app.setFont(app_font())
    app.setStyleSheet(qss())
    app.setQuitOnLastWindowClosed(False)   # 由 MainWindow.closeEvent 決定何時結束（系統匣）

    demo = False
    if backend is None:
        backend, demo = _pick_backend(argv)
    win = MainWindow(backend, version=version or APP_VERSION, demo=demo)
    win.show()
    win.restore_placement()
    win.refresh()
    return app.exec()
