# -*- coding: utf-8 -*-
"""
edge_dock.py — 可重用的「貼邊停靠 / 滑出」控制器

使用方式（任何無邊框 top-level QWidget 都能用）：

    window  : top-level 視窗（無邊框）
    panel   : window 的子元件，真正的內容；固定大小 = 展開大小
    strip   : window 的子元件，收合時顯示的細側條（需有 clicked 訊號，可選）

    dock = EdgeDockController(window, panel, strip, can_collapse=lambda: not busy)
    dock.dock("right")       # 停靠右側（滑鼠離開後自動收合）
    dock.undock()

設計重點
  * 收合時「縮小視窗本身」到側條大小，而不是把視窗移出螢幕外。
    → 多螢幕時不會跑到隔壁螢幕上，也不會被 Windows 拉回。
  * 動畫期間 panel 會貼著螢幕邊緣「內側」對齊，看起來就是從邊緣滑出。
  * 收合條件：滑鼠離開 > collapse_delay 毫秒，且沒有彈出選單 / 下拉清單 /
    對話框 / can_collapse() 為 False（例如切換中）。
  * 幾何計算都是純函式（snap_side / docked_rect / panel_offset），可無頭測試。
"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import (QEasingCurve, QEvent, QObject, QPoint, QPropertyAnimation, QRect,
                            QSize, QTimer, Signal)
from PySide6.QtGui import QCursor, QGuiApplication
from PySide6.QtWidgets import QApplication

NONE, LEFT, RIGHT = "none", "left", "right"


# =============================================================================
# 純幾何函式
# =============================================================================
def snap_side(win: QRect, avail: QRect, threshold: int) -> str:
    """視窗距離螢幕左右可用區邊緣 <= threshold（或超出邊緣）時回傳要停靠的那一側。"""
    dl = win.left() - avail.left()
    dr = avail.right() - win.right()
    if dl <= threshold and dl <= dr:
        return LEFT
    if dr <= threshold:
        return RIGHT
    return NONE


def clamp_center_y(cy: int, avail: QRect, full_h: int) -> int:
    lo = avail.top() + full_h // 2
    hi = avail.bottom() + 1 - (full_h - full_h // 2)
    if lo > hi:                      # 視窗比螢幕還高
        return avail.top() + full_h // 2
    return max(lo, min(hi, cy))


def docked_rect(side: str, avail: QRect, full: QSize, center_y: int, collapsed: bool,
                strip_w: int, tab_h: int) -> QRect:
    """計算停靠時視窗的幾何（螢幕座標）。展開 / 收合共用同一個垂直中心。"""
    cy = clamp_center_y(center_y, avail, full.height())
    if collapsed:
        w, h = strip_w, min(tab_h, full.height())
    else:
        w, h = full.width(), full.height()
    y = cy - h // 2
    y = max(avail.top(), min(y, avail.bottom() + 1 - h))
    x = avail.left() if side == LEFT else avail.right() + 1 - w
    return QRect(x, y, w, h)


def panel_offset(side: str, win_size: QSize, full: QSize) -> QPoint:
    """
    panel 在 window 內的位置。右側停靠時 panel 靠左對齊（先露出左緣）、
    左側停靠時 panel 靠右對齊（先露出右緣）→ 形成從螢幕邊緣滑出的效果。
    """
    dy = (win_size.height() - full.height()) // 2
    if side == LEFT:
        return QPoint(win_size.width() - full.width(), dy)
    if side == RIGHT:
        return QPoint(0, dy)
    return QPoint(0, 0)


def undocked_pos(side: str, avail: QRect, win: QRect, gap: int) -> QPoint:
    """解除停靠時把視窗往螢幕內側移一點，避免馬上又被吸附。"""
    if side == LEFT:
        return QPoint(avail.left() + gap, win.top())
    if side == RIGHT:
        return QPoint(avail.right() + 1 - win.width() - gap, win.top())
    return win.topLeft()


# =============================================================================
# 控制器
# =============================================================================
class EdgeDockController(QObject):
    sideChanged = Signal(str)        # "none" | "left" | "right"
    collapsedChanged = Signal(bool)
    geometryCommitted = Signal()     # 拖曳結束 / 停靠完成（可用來存設定）

    def __init__(self, window, panel, strip=None, *, strip_width: int = 22,
                 tab_height: int = 176, snap_threshold: int = 24, expand_delay: int = 120,
                 collapse_delay: int = 500, duration: int = 220,
                 can_collapse: Optional[Callable[[], bool]] = None):
        super().__init__(window)
        self.win, self.panel, self.strip = window, panel, strip
        self.strip_width, self.tab_height = strip_width, tab_height
        self.snap_threshold = snap_threshold
        self.collapse_delay = collapse_delay
        self.can_collapse = can_collapse
        self.side = NONE
        self.collapsed = False
        self.center_y: Optional[int] = None
        self.hold_open = False           # 外部可設 True 暫時不收合
        self.full_size = QSize(panel.size())
        self._screen = None
        self._dragging = False
        self._drag_off = QPoint()
        self._drag_start = QPoint()

        self._anim = QPropertyAnimation(window, b"geometry", self)
        self._anim.setDuration(duration)
        self._anim.setEasingCurve(QEasingCurve.Type.OutCubic)
        self._anim.valueChanged.connect(lambda _: self.layout_children())
        self._anim.finished.connect(self._on_anim_finished)

        self._expand_timer = QTimer(self)
        self._expand_timer.setSingleShot(True)
        self._expand_timer.setInterval(expand_delay)
        self._expand_timer.timeout.connect(self.expand)
        self._collapse_timer = QTimer(self)
        self._collapse_timer.setSingleShot(True)
        self._collapse_timer.setInterval(collapse_delay)
        self._collapse_timer.timeout.connect(self._try_collapse)
        self._poll = QTimer(self)
        self._poll.setInterval(180)
        self._poll.timeout.connect(self._poll_cursor)

        window.installEventFilter(self)
        if strip is not None and hasattr(strip, "clicked"):
            strip.clicked.connect(self.expand)
        app = QGuiApplication.instance()
        app.screenRemoved.connect(lambda _s: self._on_screens_changed())
        app.screenAdded.connect(self._hook_screen)
        for s in app.screens():
            self._hook_screen(s)

    # ---- 狀態 ----------------------------------------------------------------
    @property
    def docked(self) -> bool:
        return self.side != NONE

    def screen(self):
        g = self.win.geometry()
        s = QGuiApplication.screenAt(g.center())
        if s is None and self.side != NONE:
            probe = QPoint(g.left() + 1 if self.side == LEFT else g.right() - 1, g.center().y())
            s = QGuiApplication.screenAt(probe)
        return s or self.win.screen() or QGuiApplication.primaryScreen()

    def avail(self) -> QRect:
        s = self._screen if self._screen in QGuiApplication.screens() else self.screen()
        return s.availableGeometry()

    def target_rect(self, collapsed: Optional[bool] = None) -> QRect:
        c = self.collapsed if collapsed is None else collapsed
        cy = self.center_y if self.center_y is not None else self.avail().center().y()
        return docked_rect(self.side, self.avail(), self.full_size, cy, c,
                           self.strip_width, self.tab_height)

    # ---- 公開 API -------------------------------------------------------------
    def set_full_size(self, size: QSize):
        """內容高度改變時呼叫（例如警告列顯示 / 隱藏）。"""
        self.full_size = QSize(size)
        self.panel.setFixedSize(size)
        if self.side == NONE:
            self.win.setFixedSize(size)
        elif self._anim.state() != QPropertyAnimation.State.Running:
            self._set_geo(self.target_rect())
        self.layout_children()

    def dock(self, side: str, *, collapse: bool = True, center_y: Optional[int] = None,
             screen=None):
        if side == NONE:
            return self.undock()
        self._anim.stop()
        self._screen = screen or self.screen()
        self.side = side
        cy = center_y if center_y is not None else self.win.geometry().center().y()
        self.center_y = clamp_center_y(cy, self.avail(), self.full_size.height())
        if self.strip is not None:
            self.strip.side = side
        self.win.setMinimumSize(1, 1)
        self.win.setMaximumSize(16777215, 16777215)
        self.collapsed = bool(collapse and not self._cursor_inside())
        self._set_geo(self.target_rect())
        self.layout_children()
        self._poll.start()
        self.sideChanged.emit(side)
        self.collapsedChanged.emit(self.collapsed)
        self.geometryCommitted.emit()

    def undock(self, pos: Optional[QPoint] = None):
        if self.side == NONE:
            return
        old = self.side
        self._anim.stop(); self._poll.stop()
        self._expand_timer.stop(); self._collapse_timer.stop()
        expanded = self.target_rect(collapsed=False)
        self.side = NONE
        self.collapsed = False
        if pos is None:
            pos = undocked_pos(old, self.avail(), expanded, self.snap_threshold + 16)
        self.win.setFixedSize(self.full_size)
        self.win.move(pos)
        self.layout_children()
        self.sideChanged.emit(NONE)
        self.collapsedChanged.emit(False)
        self.geometryCommitted.emit()

    def expand(self):
        if not self.docked:
            return
        self._collapse_timer.stop()
        if not self.collapsed and self._anim.state() != QPropertyAnimation.State.Running:
            return
        self.collapsed = False
        self._animate(self.target_rect(False))
        self.collapsedChanged.emit(False)

    def collapse(self):
        if not self.docked or self.collapsed:
            return
        self._expand_timer.stop()
        self.collapsed = True
        self._animate(self.target_rect(True))
        self.collapsedChanged.emit(True)

    def is_blocked(self) -> bool:
        """有任何理由不該收合時回傳 True。"""
        if self._dragging or self.hold_open:
            return True
        if QApplication.activePopupWidget() is not None:      # 下拉清單 / 選單
            return True
        if QApplication.activeModalWidget() is not None:      # 對話框 / MessageBox
            return True
        if self.can_collapse is not None and not self.can_collapse():
            return True
        return False

    # ---- 拖曳（由標題列呼叫）---------------------------------------------------
    def drag_begin(self, gpos: QPoint):
        self._dragging = True
        self._drag_start = QPoint(gpos)
        self._drag_off = gpos - self.win.pos()

    def drag_move(self, gpos: QPoint):
        if not self._dragging:
            return
        if self.docked:
            if abs(gpos.x() - self._drag_start.x()) > self.snap_threshold * 2:
                self.undock(pos=gpos - self._drag_off)      # 往內拉 → 解除停靠
            else:                                           # 沿著邊緣上下移動
                self.center_y = clamp_center_y(
                    gpos.y() - self._drag_off.y() + self.full_size.height() // 2,
                    self.avail(), self.full_size.height())
                self._set_geo(self.target_rect(False))
            return
        self.win.move(gpos - self._drag_off)

    def drag_end(self, gpos: QPoint):
        if not self._dragging:
            return
        self._dragging = False
        if not self.docked:
            avail = self.screen().availableGeometry()
            side = snap_side(self.win.frameGeometry(), avail, self.snap_threshold)
            if side != NONE:
                self.dock(side, collapse=False)
                return
        self.geometryCommitted.emit()

    # ---- 內部 -----------------------------------------------------------------
    def _set_geo(self, r: QRect):
        self.win.setGeometry(r)

    def _animate(self, target: QRect):
        self._anim.stop()
        if self.strip is not None and not self.collapsed:
            self.strip.hide()
        self.panel.show()
        self._anim.setStartValue(self.win.geometry())
        self._anim.setEndValue(target)
        self._anim.start()

    def _on_anim_finished(self):
        self.layout_children()

    def layout_children(self):
        size = self.win.size()
        self.panel.move(panel_offset(self.side, size, self.full_size))
        strip_mode = self.docked and size.width() <= self.strip_width + 1
        if self.strip is not None:
            self.strip.setGeometry(0, 0, size.width(), size.height())
            self.strip.setVisible(strip_mode)
            if strip_mode:
                self.strip.raise_()
        self.panel.setVisible(not strip_mode)

    def _cursor_inside(self, margin: int = 2) -> bool:
        r = self.win.frameGeometry().adjusted(-margin, -margin, margin, margin)
        return r.contains(QCursor.pos())

    def _try_collapse(self):
        if not self.docked or self.collapsed:
            return
        if self.is_blocked():
            self._collapse_timer.start(self.collapse_delay)
            return
        if self._cursor_inside():
            return
        self.collapse()

    def _poll_cursor(self):
        """備援：有時 Enter/Leave 事件會在動畫或彈出視窗時遺失。"""
        if not self.docked:
            self._poll.stop()
            return
        inside = self._cursor_inside()
        if self.collapsed:
            if inside and not self._expand_timer.isActive() \
                    and self._anim.state() != QPropertyAnimation.State.Running:
                self._expand_timer.start()
        else:
            if inside:
                self._collapse_timer.stop()
            elif not self._collapse_timer.isActive():
                self._collapse_timer.start(self.collapse_delay)

    def eventFilter(self, obj, ev):
        if obj is self.win:
            t = ev.type()
            if t == QEvent.Type.Enter and self.docked:
                self._collapse_timer.stop()
                if self.collapsed:
                    self._expand_timer.start()
            elif t == QEvent.Type.Leave and self.docked:
                self._expand_timer.stop()
                if not self.collapsed:
                    self._collapse_timer.start(self.collapse_delay)
            elif t == QEvent.Type.Resize:
                self.layout_children()
        return False

    def _hook_screen(self, s):
        s.availableGeometryChanged.connect(lambda _r: self._on_screens_changed())

    def _on_screens_changed(self):
        if not self.docked:
            return
        if self._screen not in QGuiApplication.screens():
            self._screen = QGuiApplication.primaryScreen()
        self._anim.stop()
        self._set_geo(self.target_rect())
        self.layout_children()
