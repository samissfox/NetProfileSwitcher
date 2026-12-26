# -*- coding: utf-8 -*-
"""可重用的小元件：向量圖示、標題列、狀態膠囊、快速切換磚、停靠側條…"""
from __future__ import annotations

import math
import re

from PySide6.QtCore import (QPoint, QPointF, QRectF, QSize, Qt, QTimer, QVariantAnimation,
                            Signal)
from PySide6.QtGui import (QColor, QCursor, QFontMetrics, QIcon, QPainter, QPainterPath, QPen,
                         QPixmap)
from PySide6.QtWidgets import (QAbstractButton, QApplication, QButtonGroup, QComboBox, QHBoxLayout,
                             QLabel, QToolButton, QToolTip, QWidget)

from .theme import C, font, qc

# =============================================================================
# 向量圖示（不依賴圖示字型，任何電腦都畫得一樣）
# =============================================================================


def _pen(color, w=1.5):
    p = QPen(QColor(color), w)
    p.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setJoinStyle(Qt.PenJoinStyle.RoundJoin)
    return p


def paint_icon(p: QPainter, name: str, r: QRectF, color: str | QColor):
    """在 r（建議 16x16）內畫出圖示。"""
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    s = min(r.width(), r.height()) / 16.0
    p.translate(r.center().x() - 8 * s, r.center().y() - 8 * s)
    p.scale(s, s)
    col = QColor(color)
    p.setPen(_pen(col, 1.5))
    p.setBrush(Qt.BrushStyle.NoBrush)
    if name == "close":
        p.drawLine(QPointF(4.5, 4.5), QPointF(11.5, 11.5))
        p.drawLine(QPointF(11.5, 4.5), QPointF(4.5, 11.5))
    elif name == "minimize":
        p.drawLine(QPointF(4, 8.5), QPointF(12, 8.5))
    elif name == "pin":
        path = QPainterPath()
        path.moveTo(6, 2.5); path.lineTo(10, 2.5); path.lineTo(9.5, 7)
        path.lineTo(11.5, 9); path.lineTo(4.5, 9); path.lineTo(6.5, 7); path.closeSubpath()
        p.drawPath(path)
        p.drawLine(QPointF(8, 9), QPointF(8, 13.5))
    elif name == "pin_on":
        path = QPainterPath()
        path.moveTo(6, 2.5); path.lineTo(10, 2.5); path.lineTo(9.5, 7)
        path.lineTo(11.5, 9); path.lineTo(4.5, 9); path.lineTo(6.5, 7); path.closeSubpath()
        p.setBrush(col); p.drawPath(path)
        p.drawLine(QPointF(8, 9), QPointF(8, 13.5))
    elif name in ("dock_left", "dock_right", "dock"):
        p.drawRoundedRect(QRectF(2.5, 3.5, 11, 9), 2, 2)
        p.setBrush(col); p.setPen(Qt.PenStyle.NoPen)
        if name == "dock_left":
            p.drawRoundedRect(QRectF(2.5, 3.5, 4, 9), 1.5, 1.5)
        elif name == "dock_right":
            p.drawRoundedRect(QRectF(9.5, 3.5, 4, 9), 1.5, 1.5)
        else:
            p.drawRect(QRectF(10, 4.5, 2.5, 7))
    elif name == "undock":
        p.drawRoundedRect(QRectF(3.5, 4.5, 9, 7), 2, 2)
    elif name == "refresh":
        p.drawArc(QRectF(3, 3, 10, 10), 60 * 16, 270 * 16)
        p.setBrush(col); p.setPen(Qt.PenStyle.NoPen)
        tri = QPainterPath()
        tri.moveTo(10.3, 1.6); tri.lineTo(13.4, 4.6); tri.lineTo(9.3, 5.6); tri.closeSubpath()
        p.drawPath(tri)
    elif name == "gear":
        p.setPen(_pen(col, 1.4))
        for i in range(8):
            a = math.radians(i * 45)
            p.drawLine(QPointF(8 + 4.6 * math.cos(a), 8 + 4.6 * math.sin(a)),
                       QPointF(8 + 6.4 * math.cos(a), 8 + 6.4 * math.sin(a)))
        p.drawEllipse(QPointF(8, 8), 4.4, 4.4)
        p.drawEllipse(QPointF(8, 8), 1.7, 1.7)
    elif name == "warning":
        path = QPainterPath()
        path.moveTo(8, 2); path.lineTo(14.5, 13.5); path.lineTo(1.5, 13.5); path.closeSubpath()
        p.setPen(_pen(col, 1.3)); p.drawPath(path)
        p.drawLine(QPointF(8, 6.5), QPointF(8, 9.6))
        p.setBrush(col); p.setPen(Qt.PenStyle.NoPen); p.drawEllipse(QPointF(8, 11.6), 0.9, 0.9)
    elif name == "copy":
        p.setPen(_pen(col, 1.2))
        p.drawRoundedRect(QRectF(5.5, 5.5, 8, 8), 1.5, 1.5)
        p.drawPolyline([QPointF(3.5, 10), QPointF(2.5, 10), QPointF(2.5, 2.5), QPointF(10, 2.5), QPointF(10, 3.5)])
    elif name == "check":
        p.setPen(_pen(col, 1.8))
        p.drawPolyline([QPointF(3.5, 8.5), QPointF(6.5, 11.5), QPointF(12.5, 4.5)])
    elif name == "chev_left":
        p.drawPolyline([QPointF(10, 3.5), QPointF(5.5, 8), QPointF(10, 12.5)])
    elif name == "chev_right":
        p.drawPolyline([QPointF(6, 3.5), QPointF(10.5, 8), QPointF(6, 12.5)])
    elif name == "swap":
        p.drawLine(QPointF(2.5, 5.5), QPointF(13, 5.5))
        p.drawPolyline([QPointF(10.5, 3), QPointF(13, 5.5), QPointF(10.5, 8)])
        p.drawLine(QPointF(13.5, 10.5), QPointF(3, 10.5))
        p.drawPolyline([QPointF(5.5, 8), QPointF(3, 10.5), QPointF(5.5, 13)])
    elif name == "pulse":
        p.drawPolyline([QPointF(1.5, 8.5), QPointF(4.5, 8.5), QPointF(6.5, 3.5), QPointF(9.5, 13),
                        QPointF(11.5, 8.5), QPointF(14.5, 8.5)])
    elif name == "route":
        p.drawPolyline([QPointF(3.5, 12.5), QPointF(7.5, 5), QPointF(12.5, 10.5)])
        p.setBrush(col)
        for pt in (QPointF(3.5, 12.5), QPointF(7.5, 5), QPointF(12.5, 10.5)):
            p.drawEllipse(pt, 1.9, 1.9)
    elif name == "scan":
        p.drawEllipse(QPointF(8, 8), 6, 6)
        p.drawEllipse(QPointF(8, 8), 2.6, 2.6)
        p.drawLine(QPointF(8, 8), QPointF(12.3, 3.7))
    elif name == "target":
        p.drawEllipse(QPointF(8, 8), 5, 5)
        p.drawLine(QPointF(8, 1.5), QPointF(8, 4.5)); p.drawLine(QPointF(8, 11.5), QPointF(8, 14.5))
        p.drawLine(QPointF(1.5, 8), QPointF(4.5, 8)); p.drawLine(QPointF(11.5, 8), QPointF(14.5, 8))
    elif name == "play":
        path = QPainterPath(); path.moveTo(5, 3.5); path.lineTo(12.5, 8); path.lineTo(5, 12.5); path.closeSubpath()
        p.setBrush(col); p.drawPath(path)
    elif name == "stop":
        p.setBrush(col); p.drawRoundedRect(QRectF(4, 4, 8, 8), 1.5, 1.5)
    elif name == "trash":
        p.setPen(_pen(col, 1.3))
        p.drawLine(QPointF(3, 4.5), QPointF(13, 4.5)); p.drawLine(QPointF(6.5, 2.5), QPointF(9.5, 2.5))
        p.drawPolyline([QPointF(4.5, 4.5), QPointF(5.3, 13.5), QPointF(10.7, 13.5), QPointF(11.5, 4.5)])
    elif name == "chev_down":
        p.drawPolyline([QPointF(4, 6), QPointF(8, 10), QPointF(12, 6)])
    elif name == "sliders":
        p.setPen(_pen(col, 1.4))
        p.drawLine(QPointF(2.5, 4.5), QPointF(13.5, 4.5))
        p.drawLine(QPointF(2.5, 8.0), QPointF(13.5, 8.0))
        p.drawLine(QPointF(2.5, 11.5), QPointF(13.5, 11.5))
        p.setBrush(col)
        p.drawEllipse(QPointF(5.5, 4.5), 1.6, 1.6)
        p.drawEllipse(QPointF(10.5, 8.0), 1.6, 1.6)
        p.drawEllipse(QPointF(6.5, 11.5), 1.6, 1.6)
    p.restore()


def make_icon(name: str, color: str = None, size: int = 16, on_name: str = None,
              on_color: str = None) -> QIcon:
    icon = QIcon()
    for state, nm, col in ((QIcon.State.Off, name, color or C["text2"]),
                           (QIcon.State.On, on_name or name, on_color or color or C["text2"])):
        pm = QPixmap(size * 2, size * 2)
        pm.setDevicePixelRatio(2)
        pm.fill(Qt.GlobalColor.transparent)
        pa = QPainter(pm)
        paint_icon(pa, nm, QRectF(0, 0, size, size), col)
        pa.end()
        icon.addPixmap(pm, QIcon.Mode.Normal, state)
    dis = QPixmap(size * 2, size * 2); dis.setDevicePixelRatio(2); dis.fill(Qt.GlobalColor.transparent)
    pa = QPainter(dis); paint_icon(pa, name, QRectF(0, 0, size, size), C["dim"]); pa.end()
    icon.addPixmap(dis, QIcon.Mode.Disabled, QIcon.State.Off)
    return icon


def make_app_icon(dot_color: str = None) -> QIcon:
    """程式圖示：藍色圓角方塊 + 網路節點；dot_color 可加右下狀態點（系統匣用）。"""
    icon = QIcon()
    for sz in (16, 20, 24, 32, 48, 64, 256):
        pm = QPixmap(sz, sz); pm.fill(Qt.GlobalColor.transparent)
        p = QPainter(pm); p.setRenderHint(QPainter.RenderHint.Antialiasing)
        k = sz / 16.0
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(qc("primary"))
        p.drawRoundedRect(QRectF(0.5 * k, 0.5 * k, 15 * k, 15 * k), 3.6 * k, 3.6 * k)
        p.setPen(QPen(QColor("white"), 1.3 * k)); p.setBrush(QColor("white"))
        pts = [QPointF(8 * k, 4.2 * k), QPointF(4.4 * k, 11.2 * k), QPointF(11.6 * k, 11.2 * k)]
        for a in pts:
            p.drawLine(pts[0], a) if a is not pts[0] else None
        p.drawLine(pts[1], pts[2])
        for a in pts:
            p.drawEllipse(a, 1.7 * k, 1.7 * k)
        if dot_color:
            p.setPen(QPen(qc("bg"), 1.2 * k)); p.setBrush(QColor(dot_color))
            p.drawEllipse(QPointF(12.6 * k, 12.6 * k), 3.0 * k, 3.0 * k)
        p.end()
        icon.addPixmap(pm)
    return icon


# =============================================================================
# 小元件
# =============================================================================


class TitleButton(QToolButton):
    def __init__(self, icon_name, tip, parent=None, checkable=False, on_icon=None,
                 on_color=None, close=False):
        super().__init__(parent)
        self.setObjectName("CloseBtn" if close else "TitleBtn")
        self.setIcon(make_icon(icon_name, C["text2"], 16, on_icon, on_color))
        if close:
            ic = make_icon(icon_name, C["text2"])
            pm = QPixmap(32, 32); pm.setDevicePixelRatio(2); pm.fill(Qt.GlobalColor.transparent)
            pa = QPainter(pm); paint_icon(pa, icon_name, QRectF(0, 0, 16, 16), "white"); pa.end()
            ic.addPixmap(pm, QIcon.Mode.Active, QIcon.State.Off)
            self.setIcon(ic)
        self.setIconSize(QSize(14, 14))
        self.setFixedSize(26, 24)
        self.setCheckable(checkable)
        self.setToolTip(tip)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.NoFocus)


class TitleBar(QWidget):
    """自訂精簡標題列：拖曳移動 + 右側按鈕。拖曳事件交給 window 的 drag_* 方法。"""
    def __init__(self, title: str, window, parent=None, icon=True):
        super().__init__(parent)
        self._win = window
        self._drag = False
        self.setFixedHeight(34)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(11, 0, 5, 0)
        lay.setSpacing(2)
        if icon:
            ico = QLabel()
            ico.setPixmap(make_app_icon().pixmap(16, 16))
            ico.setFixedSize(16, 16)
            lay.addWidget(ico)
            lay.addSpacing(6)
        self.title = QLabel(title)
        self.title.setFont(font(12.5, 600))
        self.title.setStyleSheet(f"color:{C['text']};")
        lay.addWidget(self.title)
        self.badge = QLabel()
        self.badge.hide()
        lay.addWidget(self.badge)
        lay.addStretch(1)
        self.buttons = lay

    def add_button(self, btn):
        self.buttons.addWidget(btn)
        return btn

    def mousePressEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton:
            self._drag = True
            h = getattr(self._win, "drag_begin", None)
            if h:
                h(e.globalPosition().toPoint())
            else:
                self._off = e.globalPosition().toPoint() - self._win.frameGeometry().topLeft()
            e.accept()

    def mouseMoveEvent(self, e):
        if self._drag:
            h = getattr(self._win, "drag_move", None)
            if h:
                h(e.globalPosition().toPoint())
            else:
                self._win.move(e.globalPosition().toPoint() - self._off)

    def mouseReleaseEvent(self, e):
        if self._drag:
            self._drag = False
            h = getattr(self._win, "drag_end", None)
            if h:
                h(e.globalPosition().toPoint())


class Spinner(QWidget):
    def __init__(self, size=14, color=None, width=2.0, parent=None):
        super().__init__(parent)
        self.setFixedSize(size, size)
        self._color = color or C["primary"]
        self._w = width
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.hide()

    def _tick(self):
        self._angle = (self._angle + 9) % 360
        self.update()

    def start(self):
        self.show(); self._timer.start()

    def stop(self):
        self._timer.stop(); self.hide()

    def paintEvent(self, _):
        p = QPainter(self)
        draw_spinner(p, QRectF(self.rect()), self._angle, self._color, self._w)


def draw_spinner(p: QPainter, r: QRectF, angle: float, color, width=2.0):
    p.save()
    p.setRenderHint(QPainter.RenderHint.Antialiasing)
    r = r.adjusted(width, width, -width, -width)
    c = QColor(color); c.setAlpha(55)
    p.setPen(QPen(c, width)); p.drawEllipse(r)
    pen = QPen(QColor(color), width); pen.setCapStyle(Qt.PenCapStyle.RoundCap)
    p.setPen(pen)
    p.drawArc(r, int(-angle * 16), int(100 * 16))
    p.restore()


class Tag(QLabel):
    """小膠囊標籤，例如 DHCP / 自動。"""
    STY = {
        "info":    ("#9CC3FF", "#162746", "#24406E"),
        "neutral": (C["text2"], "#1D2638", "#2B364C"),
        "success": (C["success"], C["success_bg"], "#235A3A"),
        "teal":    ("#5EEAD4", "#102F35", "#1F6068"),
    }

    def __init__(self, text="", kind="info", parent=None):
        super().__init__(text, parent)
        self.setFont(font(10.5, 600))
        self.set_kind(kind)
        self.setFixedHeight(19)
        self.setAlignment(Qt.AlignmentFlag.AlignCenter)

    def set_kind(self, kind):
        fg, bg, bd = self.STY[kind]
        self.setStyleSheet(f"QLabel{{color:{fg};background:{bg};border:1px solid {bd};"
                           f"border-radius:4px;padding:0 6px;}}")


class StatusPill(QWidget):
    """● 已連線 / ● 已中斷 / ◌ 切換中"""
    KINDS = {
        "connected": ("success", "已連線"),
        "disconnected": ("danger", "已中斷連線"),
        "switching": ("primary", "切換中…"),
        "refreshing": ("muted", "讀取中…"),
        "unknown": ("muted", "未知"),
        "idle": ("muted", "就緒"),
        "running": ("primary", "執行中…"),
        "done": ("success", "完成"),
        "stopped": ("warning", "已停止"),
        "error": ("danger", "錯誤"),
    }

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(20)
        self._kind = "unknown"
        self._text = ""
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.set_kind("unknown")

    def _tick(self):
        self._angle = (self._angle + 9) % 360
        self.update()

    def set_kind(self, kind, text=None):
        self._kind = kind
        col, default = self.KINDS.get(kind, self.KINDS["unknown"])
        self._col = C[col]
        self._text = text or default
        fm = QFontMetrics(font(11, 600))
        self.setFixedWidth(fm.horizontalAdvance(self._text) + 28)
        if kind in ("switching", "refreshing", "running"):
            self._timer.start()
        else:
            self._timer.stop()
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        bg = QColor(self._col); bg.setAlpha(30)
        bd = QColor(self._col); bd.setAlpha(70)
        p.setPen(QPen(bd, 1)); p.setBrush(bg)
        p.drawRoundedRect(r, r.height() / 2, r.height() / 2)
        if self._kind in ("switching", "refreshing", "running"):
            draw_spinner(p, QRectF(6, 4, 12, 12), self._angle, self._col, 1.8)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            glow = QColor(self._col); glow.setAlpha(60)
            p.setBrush(glow); p.drawEllipse(QPointF(12, 10), 5, 5)
            p.setBrush(QColor(self._col)); p.drawEllipse(QPointF(12, 10), 3, 3)
        p.setPen(QColor(self._col)); p.setFont(font(11, 600))
        p.drawText(QRectF(21, 0, self.width() - 23, self.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self._text)


class CopyLabel(QLabel):
    """點一下即可複製內容（IP 等）。"""
    def __init__(self, text="", mono=True, px=12.5, parent=None):
        super().__init__(text, parent)
        self._copy_text = ""
        self.setFont(font(px, 500, mono=mono))
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.setMinimumHeight(max(20, QFontMetrics(self.font()).height() + 2))
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.NoTextInteraction)
        self._base = f"color:{C['text']};"
        self.setStyleSheet(self._base)

    def set_value(self, text, copy_text=None, tip=None):
        self.setText(text)
        self._copy_text = copy_text if copy_text is not None else text
        self.setToolTip((tip + "\n" if tip else "") + ("點一下複製" if self._copy_text else ""))
        self.setCursor(Qt.CursorShape.PointingHandCursor if self._copy_text
                       else Qt.CursorShape.ArrowCursor)

    def enterEvent(self, e):
        if self._copy_text:
            self.setStyleSheet(f"color:{C['primary_h']};")
        super().enterEvent(e)

    def leaveEvent(self, e):
        self.setStyleSheet(self._base)
        super().leaveEvent(e)

    def mouseReleaseEvent(self, e):
        if e.button() == Qt.MouseButton.LeftButton and self._copy_text:
            QApplication.clipboard().setText(self._copy_text)
            QToolTip.showText(QCursor.pos(), f"已複製  {self._copy_text}", self)
        super().mouseReleaseEvent(e)


class ElideLabel(QLabel):
    """單行、超出寬度時以 … 截斷，tooltip 顯示完整內容。"""
    def __init__(self, text="", parent=None, mode=Qt.TextElideMode.ElideRight):
        super().__init__(parent)
        self._full = text
        self._mode = mode
        self.setMinimumWidth(10)
        self.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        from PySide6.QtWidgets import QSizePolicy
        self.setSizePolicy(QSizePolicy.Policy.Ignored, QSizePolicy.Policy.Preferred)
        self.setText(text)

    def setText(self, text):
        self._full = text or ""
        self._update()

    def full_text(self):
        return self._full

    def resizeEvent(self, e):
        super().resizeEvent(e)
        self._update()

    def _update(self):
        fm = QFontMetrics(self.font())
        el = fm.elidedText(self._full, self._mode, max(10, self.width()))
        QLabel.setText(self, el)
        if el != self._full and not self.toolTip():
            self.setToolTip(self._full)

    def minimumSizeHint(self):
        return QSize(10, max(super().minimumSizeHint().height(), QFontMetrics(self.font()).height() + 2))


# =============================================================================
# 快速切換磚
# =============================================================================
PREFIX_RE = re.compile(r"^\s*組別\s*\d+\s*[-–—:：]\s*")


def short_name(name: str) -> str:
    """'組別 2 - 設備測試網段 (VLAN 10)' → '設備測試網段 (VLAN 10)'（編號已顯示在徽章）"""
    s = PREFIX_RE.sub("", name or "").strip()
    return s or (name or "").strip()


def profile_summary(p: dict, proto: str = "v4") -> tuple[str, int]:
    """回傳 (第二行文字, vlan)"""
    vlan = int(p.get("vlan_id") or 0)
    if proto == "v6":
        mode = (p.get("ipv6_mode") or "keep").strip().lower()
        if mode == "auto":
            return "SLAAC / DHCPv6", vlan
        if mode == "static":
            ip6 = (p.get("ipv6_address") or "").strip()
            pf6 = int(p.get("ipv6_prefix") or 64)
            return (f"{ip6}/{pf6}" if ip6 else "未設定 IPv6"), vlan
        return "不變更 IPv6", vlan
    if p.get("dhcp_enabled"):
        return "DHCP 自動取得", vlan
    return (p.get("ip_address") or "—"), vlan


class ProfileTile(QAbstractButton):
    def __init__(self, profile: dict, parent=None):
        super().__init__(parent)
        self.profile = profile
        self.proto_mode = "v4"
        self.active = False
        self.loading = False
        self._angle = 0
        self._hover = False
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.setFixedHeight(54)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.setFocusPolicy(Qt.FocusPolicy.TabFocus)
        self.set_profile(profile)

    def set_proto_mode(self, mode: str):
        m = "v6" if mode == "v6" else "v4"
        if self.proto_mode != m:
            self.proto_mode = m
            self.update()

    def sizeHint(self):
        return QSize(170, 54)

    def set_profile(self, p):
        self.profile = p
        txt, vlan = profile_summary(p)
        lines = [p.get("name", ""), f"網卡：{p.get('adapter_name', '')}"]
        if p.get("dhcp_enabled"):
            lines.append("IP：DHCP 自動取得")
        else:
            lines.append(f"IP：{p.get('ip_address')} / {p.get('subnet_mask')}")
            lines.append(f"閘道：{p.get('gateway') or '（不設定）'}")
        if p.get("dns_dhcp"):
            lines.append("DNS：自動取得")
        else:
            d = " , ".join(x for x in (p.get("dns_primary"), p.get("dns_secondary")) if x)
            lines.append(f"DNS：{d or '（不設定）'}")
        lines.append(f"VLAN：{vlan if vlan else '不使用'}")
        v6_mode = (p.get("ipv6_mode") or "keep").strip().lower()
        if v6_mode == "auto":
            lines.append("IPv6：SLAAC / DHCPv6 自動")
        elif v6_mode == "static":
            lines.append(f"IPv6：{p.get('ipv6_address') or '—'}/{p.get('ipv6_prefix') or 64}")
        else:
            lines.append("IPv6：不變更")
        lines.append(f"快速鍵：Ctrl+{p.get('id')}")
        self.setToolTip("\n".join(lines))
        self.update()

    def set_active(self, on):
        self.active = on; self.update()

    def set_loading(self, on):
        self.loading = on
        self._timer.start() if on else self._timer.stop()
        self.update()

    def _tick(self):
        self._angle = (self._angle + 9) % 360
        self.update()

    def enterEvent(self, e):
        self._hover = True; self.update(); super().enterEvent(e)

    def leaveEvent(self, e):
        self._hover = False; self.update(); super().leaveEvent(e)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.75, 0.75, -0.75, -0.75)
        enabled = self.isEnabled() or self.loading
        if self.loading:
            bg, bd, bw = qc("primary_bg"), qc("primary"), 1.5
        elif self.active:
            bg, bd, bw = qc("success_bg"), qc("success_bd"), 1.5
        elif self._hover and self.isEnabled():
            bg, bd, bw = qc("tile_hover"), qc("tile_border_h"), 1.0
        else:
            bg, bd, bw = qc("tile"), qc("tile_border"), 1.0
        if self.isDown() and self.isEnabled():
            bg = bg.darker(115)
        if not enabled:
            p.setOpacity(0.42)
        p.setPen(QPen(bd, bw)); p.setBrush(bg)
        p.drawRoundedRect(r, 8, 8)
        if self.active and not self.loading:   # 左側亮條
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(qc("success"))
            p.drawRoundedRect(QRectF(0.75, 12, 3, self.height() - 24), 1.5, 1.5)

        pad = 10
        # 徽章 / spinner
        b = QRectF(pad, 9, 18, 18)
        if self.loading:
            draw_spinner(p, b.adjusted(1, 1, -1, -1), self._angle, C["primary_h"], 2)
        else:
            p.setPen(Qt.PenStyle.NoPen)
            p.setBrush(qc("success") if self.active else QColor("#26324A"))
            p.drawRoundedRect(b, 5, 5)
            p.setPen(QColor("#062012") if self.active else qc("text2"))
            p.setFont(font(11, 700))
            p.drawText(b, Qt.AlignmentFlag.AlignCenter, str(self.profile.get("id", "")))
        # 名稱
        name_x = pad + 25
        name_w = self.width() - name_x - pad - (12 if self.active else 0)
        f1 = font(12.5, 600)
        p.setFont(f1)
        p.setPen(qc("text"))
        disp = short_name(self.profile.get("name", ""))
        if int(self.profile.get("vlan_id") or 0):   # VLAN 已用膠囊顯示 → 名稱去掉重複的 (VLAN n)
            disp = re.sub(r"\s*[(（]\s*VLAN\s*\d+\s*[)）]\s*$", "", disp, flags=re.I) or disp
        nm = QFontMetrics(f1).elidedText(disp,
                                          Qt.TextElideMode.ElideRight, int(name_w))
        p.drawText(QRectF(name_x, 8, name_w, 20),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, nm)
        if self.active and not self.loading:
            paint_icon(p, "check", QRectF(self.width() - pad - 12, 12, 12, 12), C["success"])
        # 第二行
        y2 = 31
        txt, vlan = profile_summary(self.profile, self.proto_mode)
        right = self.width() - pad
        if self.loading:
            txt, vlan = "正在切換…", 0
        if vlan:
            pf = font(10, 600)
            pill = f"VLAN {vlan}"
            pw = QFontMetrics(pf).horizontalAdvance(pill) + 10
            pr = QRectF(right - pw, y2 + 1, pw, 15)
            p.setPen(QPen(QColor("#2E3C57"), 1)); p.setBrush(QColor("#1E2940") if not self.active else QColor("#163A27"))
            p.drawRoundedRect(pr, 4, 4)
            p.setFont(pf); p.setPen(QColor("#9DB4DA") if not self.active else qc("success"))
            p.drawText(pr, Qt.AlignmentFlag.AlignCenter, pill)
            right = pr.left() - 6
        if self.proto_mode == "v6":
            is_ip = ((self.profile.get("ipv6_mode") or "keep") == "static") and not self.loading
        else:
            is_ip = not self.profile.get("dhcp_enabled") and not self.loading
        f2 = font(11.5, 500, mono=is_ip) if is_ip else font(11.5, 500)
        p.setFont(f2)
        p.setPen(qc("primary_h") if self.loading else (QColor("#BFE9CF") if self.active else qc("muted")))
        t2 = QFontMetrics(f2).elidedText(txt, Qt.TextElideMode.ElideRight, int(right - pad))
        p.drawText(QRectF(pad, y2, right - pad, 17),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, t2)
        if self.hasFocus():
            p.setOpacity(1)
            p.setPen(QPen(qc("primary"), 1.2, Qt.PenStyle.DashLine)); p.setBrush(Qt.BrushStyle.NoBrush)
            p.drawRoundedRect(r.adjusted(2, 2, -2, -2), 6, 6)


# =============================================================================
# 停靠收合時的細側條
# =============================================================================
class DockStrip(QWidget):
    clicked = Signal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.side = "right"
        self.state = "matched"      # matched | unmatched | disconnected | switching
        self.number = ""
        self.label = ""
        self._angle = 0
        self._timer = QTimer(self)
        self._timer.setInterval(16)
        self._timer.timeout.connect(self._tick)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self.hide()

    def _tick(self):
        self._angle = (self._angle + 9) % 360
        self.update()

    def set_info(self, state, number, label, tip=""):
        self.state, self.number, self.label = state, str(number or ""), label or ""
        self._timer.start() if state == "switching" else self._timer.stop()
        self.setToolTip(tip)
        self.update()

    def mouseReleaseEvent(self, e):
        self.clicked.emit()

    def color(self):
        return {"matched": C["success"], "unmatched": C["warning"],
                "disconnected": C["danger"], "switching": C["primary_h"]}.get(self.state, C["muted"])

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        w, h = self.width(), self.height()
        rad = 8.0
        # 只有朝螢幕內側的兩個角是圓的
        path = QPainterPath()
        r = QRectF(0.5, 0.5, w - 1, h - 1)
        if self.side == "right":
            path.moveTo(r.right() + 1, r.top())
            path.lineTo(r.left() + rad, r.top())
            path.arcTo(QRectF(r.left(), r.top(), 2 * rad, 2 * rad), 90, 90)
            path.lineTo(r.left(), r.bottom() - rad)
            path.arcTo(QRectF(r.left(), r.bottom() - 2 * rad, 2 * rad, 2 * rad), 180, 90)
            path.lineTo(r.right() + 1, r.bottom())
        else:
            path.moveTo(r.left() - 1, r.top())
            path.lineTo(r.right() - rad, r.top())
            path.arcTo(QRectF(r.right() - 2 * rad, r.top(), 2 * rad, 2 * rad), 90, -90)
            path.lineTo(r.right(), r.bottom() - rad)
            path.arcTo(QRectF(r.right() - 2 * rad, r.bottom() - 2 * rad, 2 * rad, 2 * rad), 0, -90)
            path.lineTo(r.left() - 1, r.bottom())
        p.setPen(QPen(qc("tile_border_h"), 1)); p.setBrush(qc("card"))
        p.drawPath(path)
        col = QColor(self.color())
        # 內側色條
        bar_x = 3 if self.side == "right" else w - 5
        bar = QColor(col); bar.setAlpha(150)
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(bar)
        p.drawRoundedRect(QRectF(bar_x, 18, 2, h - 36), 1, 1)
        cx = w / 2 + (1 if self.side == "right" else -1)
        y = 14
        # 狀態點 / spinner
        if self.state == "switching":
            draw_spinner(p, QRectF(cx - 6, y - 6, 12, 12), self._angle, col, 1.8)
        else:
            g = QColor(col); g.setAlpha(60)
            p.setBrush(g); p.drawEllipse(QPointF(cx, y), 5.5, 5.5)
            p.setBrush(col); p.drawEllipse(QPointF(cx, y), 3.2, 3.2)
        y += 13
        # 組別編號
        if self.number:
            p.setFont(font(12, 700)); p.setPen(qc("text"))
            p.drawText(QRectF(0, y, w, 18), Qt.AlignmentFlag.AlignCenter, self.number)
            y += 20
        # 直排縮寫
        p.setFont(font(11, 500)); p.setPen(qc("text2"))
        fm = QFontMetrics(font(11, 500))
        lh = fm.height() - 2
        for ch in self.label:
            if y + lh > h - 22:
                break
            p.drawText(QRectF(0, y, w, lh), Qt.AlignmentFlag.AlignCenter, ch)
            y += lh
        # 底部箭頭（提示可滑出）
        paint_icon(p, "chev_left" if self.side == "right" else "chev_right",
                   QRectF(cx - 6, h - 19, 12, 12), C["muted"])


def strip_label(profile_name: str | None, max_chars=4) -> str:
    """直排縮寫：中文取前 4 字，英文取前 4 個字元。"""
    if not profile_name:
        return "未匹配"
    s = short_name(profile_name)
    s = re.sub(r"\s*\(.*?\)\s*", "", s).strip() or s
    return s.replace(" ", "")[:max_chars]


# =============================================================================
# 分段頁籤（編輯視窗 1~6）
# =============================================================================
class SegmentButton(QAbstractButton):
    def __init__(self, text, parent=None, icon_name: str = ""):
        super().__init__(parent)
        self.setText(text)
        self.setCheckable(True)
        self.icon_name = icon_name
        self.error = False
        self.dirty = False
        self.running = False
        self.setFixedHeight(28)
        self.setCursor(Qt.CursorShape.PointingHandCursor)
        self._hover = False

    def enterEvent(self, e):
        self._hover = True; self.update()

    def leaveEvent(self, e):
        self._hover = False; self.update()

    def sizeHint(self):
        w = QFontMetrics(font(11.5, 600)).horizontalAdvance(self.text()) + 16
        if self.icon_name:
            w += 18
        return QSize(max(54, w), 28)

    def minimumSizeHint(self):
        return QSize(48, 28)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(1.5, 1.5, -1.5, -1.5)
        if self.icon_name:
            self._paint_with_icon(p, r)
            return
        if self.isChecked():
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(qc("primary"))
            p.drawRoundedRect(r, 5, 5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#222D42"))
            p.drawRoundedRect(r, 5, 5)
        p.setFont(font(12, 600 if self.isChecked() else 500))
        p.setPen(QColor("white") if self.isChecked() else qc("text2"))
        p.drawText(r, Qt.AlignmentFlag.AlignCenter, self.text())
        if self.error or self.dirty:
            p.setPen(QPen(qc("card"), 1.5))
            p.setBrush(qc("danger") if self.error else qc("warning"))
            p.drawEllipse(QPointF(r.right() - 6, r.top() + 6), 3.2, 3.2)


    def _paint_with_icon(self, p, r):
        on = self.isChecked()
        if on:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(qc("primary"))
            p.drawRoundedRect(r, 5, 5)
        elif self._hover:
            p.setPen(Qt.PenStyle.NoPen); p.setBrush(QColor("#222D42"))
            p.drawRoundedRect(r, 5, 5)
        f = font(11.5, 600 if on else 500)
        tw = QFontMetrics(f).horizontalAdvance(self.text())
        total = 13 + 4 + tw
        x0 = r.center().x() - total / 2
        col = "#FFFFFF" if on else C["muted"]
        paint_icon(p, self.icon_name, QRectF(x0, r.center().y() - 6.5, 13, 13), col)
        p.setFont(f)
        p.setPen(QColor("white") if on else qc("text2"))
        p.drawText(QRectF(x0 + 17, r.top(), tw + 2, r.height()),
                   Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft, self.text())
        if self.running:   # 背景仍在執行的工具
            p.setPen(QPen(QColor(C["primary"]) if on else qc("field"), 1.5))
            p.setBrush(qc("success"))
            p.drawEllipse(QPointF(r.right() - 6, r.top() + 6), 3.4, 3.4)


class SegmentedTabs(QWidget):
    currentChanged = Signal(int)

    def __init__(self, labels, parent=None, icons=None):
        super().__init__(parent)
        self.setObjectName("Segmented")
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setStyleSheet(f"#Segmented{{background:{C['field']};border:1px solid {C['field_border']};border-radius:7px;}}")
        lay = QHBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)
        self.group = QButtonGroup(self)
        self.group.setExclusive(True)
        self.btns = []
        for i, t in enumerate(labels):
            b = SegmentButton(t, icon_name=(icons[i] if icons else ""))
            self.group.addButton(b, i)
            lay.addWidget(b, b.sizeHint().width())
            self.btns.append(b)
        self.btns[0].setChecked(True)
        self.group.idClicked.connect(self.currentChanged.emit)

    def set_current(self, i):
        self.btns[i].setChecked(True)

    def current(self):
        return self.group.checkedId()

    def set_running(self, i, on):
        self.btns[i].running = bool(on)
        self.btns[i].update()


class ChevronCombo(QComboBox):
    """下拉選單 + 自繪箭頭（QSS 把原生箭頭隱藏了）。"""
    def paintEvent(self, e):
        super().paintEvent(e)
        p = QPainter(self)
        col = C["dim"] if not self.isEnabled() else C["muted"]
        paint_icon(p, "chev_down", QRectF(self.width() - 20, (self.height() - 12) / 2, 12, 12), col)


# =============================================================================
# 方案三：內嵌卡片右側直立分段撥桿（v4 / v6）
# =============================================================================
class ProtoSwitch(QWidget):
    """精簡 28px 寬直立分段開關，內嵌於狀態卡／設定卡右側切換 IPv4 與 IPv6。"""

    protoChanged = Signal(str)  # "v4" | "v6"

    def __init__(self, initial: str = "v4", parent=None):
        super().__init__(parent)
        self._mode = "v6" if initial == "v6" else "v4"
        self.setFixedWidth(28)
        self.setMinimumHeight(64)
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, True)
        self.setObjectName("ProtoSwitch")
        self.setStyleSheet(
            f"#ProtoSwitch{{background:{C['field']};border:1px solid {C['tile_border']};border-radius:7px;}}"
        )
        self.setToolTip("點擊切換顯示／設定 IPv4 或 IPv6")

        from PySide6.QtWidgets import QPushButton, QSizePolicy, QVBoxLayout
        lay = QVBoxLayout(self)
        lay.setContentsMargins(2, 2, 2, 2)
        lay.setSpacing(2)

        self.btn_v4 = QPushButton("v4", self)
        self.btn_v6 = QPushButton("v6", self)
        for b, mode in ((self.btn_v4, "v4"), (self.btn_v6, "v6")):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setFont(font(11, 700, mono=True))
            b.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Expanding)
            b.setMinimumHeight(26)
            b.setFocusPolicy(Qt.FocusPolicy.NoFocus)
            b.clicked.connect(lambda _=False, m=mode: self.set_mode(m, emit=True))
            lay.addWidget(b, 1)

        self._apply_styles()

    def mode(self) -> str:
        return self._mode

    def set_mode(self, mode: str, *, emit: bool = False):
        target = "v6" if mode == "v6" else "v4"
        changed = target != self._mode
        self._mode = target
        self._apply_styles()
        if emit and changed:
            self.protoChanged.emit(target)

    def _apply_styles(self):
        v4_on = self._mode == "v4"
        base_off = (
            f"QPushButton{{background:transparent;border:none;border-radius:5px;"
            f"color:{C['muted']};padding:0;min-height:0;}}"
            f"QPushButton:hover{{color:{C['text']};background:#1A2438;}}"
        )
        v4_style = (
            f"QPushButton{{background:{C['primary']};border:none;border-radius:5px;"
            f"color:#FFFFFF;padding:0;min-height:0;font-weight:700;}}"
            if v4_on else base_off
        )
        v6_style = (
            "QPushButton{background:#0D9488;border:none;border-radius:5px;"
            "color:#FFFFFF;padding:0;min-height:0;font-weight:700;}"
            if not v4_on else base_off
        )
        self.btn_v4.setStyleSheet(v4_style)
        self.btn_v6.setStyleSheet(v6_style)
