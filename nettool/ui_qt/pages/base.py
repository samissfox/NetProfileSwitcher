# -*- coding: utf-8 -*-
"""
網路工具頁的共用骨架：

    ┌ 表單卡（目標 + 參數 + 開始/停止）┐
    ├ 統計列（大數字 + 小標籤）        ┤
    ├ 細進度條                         ┤
    └ 結果卡（狀態膠囊 · 複製 · 清除 + 等寬可選取輸出）┘

背景工作：ToolRun 以 Python 執行緒執行 backend 方法，事件放進 queue，
UI 以 QTimer 每 60ms 批次取出（避免大量 signal 造成卡頓）。
按「停止」→ cancel.set() 並「立即」把 UI 切回閒置；之後殘留事件一律丟棄。
"""
from __future__ import annotations

import html
import queue
import threading
import time
from typing import Callable, Optional

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QTimer, QUrl, Signal
from PySide6.QtGui import QAction, QCursor, QFontMetrics, QKeySequence, QPainter, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QHBoxLayout, QLabel, QLineEdit, QMenu,
                             QPushButton, QSizePolicy, QSpinBox, QTextBrowser, QToolButton,
                             QToolTip, QVBoxLayout, QWidget)

from ..backend_interface import BackendError
from ..theme import C, font, qc
from ..validators import validate_host
from ..widgets import StatusPill, make_icon, paint_icon


# =============================================================================
# 背景執行
# =============================================================================
class ToolRun:
    """在 daemon 執行緒跑 fn(cancel, emit)；UI 端以 drain() 取事件。"""

    def __init__(self, fn: Callable[[threading.Event, Callable[[dict], None]], None]):
        self.cancel = threading.Event()
        self._q: "queue.SimpleQueue[dict]" = queue.SimpleQueue()
        self.error: Optional[str] = None
        self.done = False
        self._fn = fn
        self.thread = threading.Thread(target=self._main, daemon=True, name="nettool-tool")

    def start(self):
        self.thread.start()
        return self

    def _emit(self, ev: dict):
        if not self.cancel.is_set():
            self._q.put(ev)

    def _main(self):
        try:
            self._fn(self.cancel, self._emit)
        except BackendError as e:
            self.error = str(e)
        except Exception as e:  # noqa: BLE001
            self.error = f"{e.__class__.__name__}: {e}"
        finally:
            self.done = True

    def drain(self, limit: int = 5000) -> list[dict]:
        out = []
        try:
            while len(out) < limit:
                out.append(self._q.get_nowait())
        except queue.Empty:
            pass
        return out

    def stop(self):
        self.cancel.set()


# =============================================================================
# 小元件
# =============================================================================
def esc(t) -> str:
    return html.escape(str(t)).replace(" ", "&nbsp;")


def seg(text, color: str = None, bold=False, copy: str = None) -> str:
    """一段等寬文字；copy 有值 → 可點擊複製（顯示為淡藍色）。"""
    body = esc(text)
    style = []
    if color:
        style.append(f"color:{color}")
    if bold:
        style.append("font-weight:700")
    st = f' style="{";".join(style)}"' if style else ""
    if copy:
        return f'<a href="copy:{html.escape(copy)}"{st}>{body}</a>'
    return f"<span{st}>{body}</span>"


class LogView(QTextBrowser):
    """等寬、可選取、自動捲動；<a href="copy:…"> 點一下複製。"""

    def __init__(self, placeholder="", parent=None):
        super().__init__(parent)
        self.setObjectName("Log")
        self.setOpenLinks(False)
        self.setOpenExternalLinks(False)
        self.setFont(font(12, 400, mono=True))
        self.setLineWrapMode(QTextBrowser.LineWrapMode.NoWrap)
        self.setPlaceholderText(placeholder)
        self.document().setDefaultStyleSheet(
            f"a {{ color: #9CC3FF; text-decoration: none; }} p {{ margin: 0; }}")
        self.document().setDocumentMargin(2)
        self.anchorClicked.connect(self._on_link)
        self.setTextInteractionFlags(Qt.TextInteractionFlag.TextSelectableByMouse
                                     | Qt.TextInteractionFlag.LinksAccessibleByMouse
                                     | Qt.TextInteractionFlag.TextSelectableByKeyboard)
        self.setMinimumHeight(90)
        self.setStyleSheet(f"color:{C['text2']};")

    def sizeHint(self):
        return QSize(300, 120)

    def _on_link(self, url: QUrl):
        s = url.toString()
        if s.startswith("copy:"):
            val = s[5:]
            QApplication.clipboard().setText(val)
            QToolTip.showText(QCursor.pos(), f"已複製  {val}", self)

    def add(self, html_line: str):
        sb = self.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        self.append(html_line)
        if at_bottom:
            sb.setValue(sb.maximum())

    def set_lines(self, lines: list[str]):
        sb = self.verticalScrollBar()
        at_bottom = sb.value() >= sb.maximum() - 4
        self.setHtml("<br>".join(lines))
        if at_bottom:
            sb.setValue(sb.maximum())


class StatCell(QWidget):
    def __init__(self, label, parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self); v.setContentsMargins(0, 0, 0, 0); v.setSpacing(0)
        self.value = QLabel("—"); self.value.setFont(font(14.5, 700, mono=True))
        self.value.setAlignment(Qt.AlignmentFlag.AlignCenter)
        self.label = QLabel(label); self.label.setProperty("role", "muted")
        self.label.setAlignment(Qt.AlignmentFlag.AlignCenter)
        v.addWidget(self.value); v.addWidget(self.label)
        self.set("—")

    def set(self, value, color: str = None, tip: str = ""):
        self.value.setText(str(value))
        self.value.setStyleSheet(f"color:{color or C['text']};")
        self.setToolTip(tip)

    def set_label(self, label: str):
        self.label.setText(label)


class StatRow(QFrame):
    def __init__(self, labels, parent=None):
        super().__init__(parent)
        self.setObjectName("Card")
        h = QHBoxLayout(self); h.setContentsMargins(6, 6, 6, 5); h.setSpacing(0)
        self.cells = {}
        for i, (key, label) in enumerate(labels):
            if i:
                sep = QFrame(); sep.setFixedWidth(1); sep.setStyleSheet(f"background:{C['card_border']};")
                h.addWidget(sep)
            c = StatCell(label); self.cells[key] = c
            h.addWidget(c, 1)

    def __getitem__(self, k) -> StatCell:
        return self.cells[k]

    def reset(self):
        for c in self.cells.values():
            c.set("—", C["dim"])


class ThinProgress(QWidget):
    """3px 進度條；value=None → 不確定（來回流動）。"""

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(3)
        self._v: Optional[float] = 0.0
        self._phase = 0.0
        self._active = False
        self._t = QTimer(self)
        self._t.setInterval(16)
        self._t.timeout.connect(self._tick)

    def _tick(self):
        self._phase = (self._phase + 0.012) % 1.0
        self.update()

    def set_value(self, v: Optional[float], active=True):
        self._v, self._active = v, active
        (self._t.start() if (v is None and active) else self._t.stop())
        self.update()

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect())
        p.setPen(Qt.PenStyle.NoPen); p.setBrush(qc("#1A2333"))
        p.drawRoundedRect(r, 1.5, 1.5)
        if not self._active and not self._v:
            return
        p.setBrush(qc("primary") if self._active else qc("#3A4A68"))
        if self._v is None:
            w = r.width() * 0.28
            x = (r.width() + w) * self._phase - w
            p.drawRoundedRect(QRectF(max(0, x), 0, min(w, r.width() - max(0, x)), r.height()), 1.5, 1.5)
        else:
            p.drawRoundedRect(QRectF(0, 0, r.width() * max(0.0, min(1.0, self._v)), r.height()), 1.5, 1.5)


def field_label(text, width=None) -> QLabel:
    l = QLabel(text); l.setProperty("role", "fieldlabel")
    if width:
        l.setFixedWidth(width)
    return l


def spin(lo, hi, val, suffix="", width=64, step=1) -> QSpinBox:
    s = QSpinBox(); s.setRange(lo, hi); s.setValue(int(val)); s.setSingleStep(step)
    # 不用 NoButtons：Qt 在 NoButtons + QSS 邊框時會把內部編輯框算成 1px 寬（顯示空白）。
    # 改以 QSS 把上下按鈕寬度設為 0；滑鼠滾輪 / 方向鍵仍可調整。
    s.setSuffix(suffix); s.setFixedWidth(width)
    s.setFont(font(12, 500, mono=True))
    s.setAlignment(Qt.AlignmentFlag.AlignRight | Qt.AlignmentFlag.AlignVCenter)
    s.setAccelerated(True)
    return s


# =============================================================================
# 工具頁基底
# =============================================================================
class ToolContext:
    """頁面需要的外部資源（由 MainWindow 提供）。"""

    def __init__(self, backend, settings: dict, get_status: Callable[[], dict],
                 save: Callable[[], None]):
        self.backend = backend
        self.settings = settings                 # app_settings
        self.get_status = get_status
        self.save = save

    @property
    def tools(self) -> dict:
        return self.settings.setdefault("tools", {})

    def remember_target(self, t: str):
        rec = [x for x in self.tools.get("recent_targets", []) if x != t]
        self.tools["recent_targets"] = ([t] + rec)[:8]


class ToolPage(QWidget):
    runningChanged = Signal(bool)
    KEY = ""                      # tools 設定中的鍵：ping / tracert / scan
    POLL_MS = 60

    def __init__(self, ctx: ToolContext, parent=None):
        super().__init__(parent)
        self.ctx = ctx
        self.cfg = ctx.tools.setdefault(self.KEY, {})
        self._run: Optional[ToolRun] = None
        self._t0 = 0.0
        self._timer = QTimer(self)
        self._timer.setInterval(self.POLL_MS)
        self._timer.timeout.connect(self._poll)
        self.root = QVBoxLayout(self)
        self.root.setContentsMargins(0, 0, 0, 0)
        self.root.setSpacing(7)
        self.form = QFrame(); self.form.setObjectName("Card")
        self.form_l = QVBoxLayout(self.form)
        self.form_l.setContentsMargins(10, 8, 10, 8); self.form_l.setSpacing(6)
        self.root.addWidget(self.form)
        sc_esc = QShortcut(QKeySequence("Esc"), self)
        sc_esc.setContext(Qt.ShortcutContext.WidgetWithChildrenShortcut)
        sc_esc.activated.connect(self.stop)

    # 讓 QStackedWidget 以「切換」頁的高度為準，工具頁自行伸縮
    def sizeHint(self):
        return QSize(340, 300)

    def minimumSizeHint(self):
        return QSize(300, 260)

    # ---- 建構輔助 ---------------------------------------------------------
    def build_target_row(self, placeholder="IP 或主機名稱") -> QHBoxLayout:
        row = QHBoxLayout(); row.setSpacing(6)
        row.addWidget(field_label("目標", 30))
        self.ed_target = QLineEdit(self.cfg.get("target", ""))
        self.ed_target.setPlaceholderText(placeholder)
        self.ed_target.setFont(font(12.5, 500, mono=True))
        self.ed_target.setClearButtonEnabled(True)
        self.ed_target.returnPressed.connect(self.toggle)
        self.ed_target.textChanged.connect(lambda _t: self._set_target_error(None, soft=True))
        row.addWidget(self.ed_target, 1)
        # 欄位右側的「帶入」小圖示：目前網卡 IP / 閘道 / DNS / 最近使用
        self.fill_menu = QMenu(self)
        self.btn_fill = QAction(make_icon("target", C["primary_h"], 16), "帶入", self)
        self.btn_fill.setToolTip("帶入目前網卡 IP / 閘道 / DNS 或最近使用的目標")
        self.btn_fill.triggered.connect(self._show_fill_menu)
        self.ed_target.addAction(self.btn_fill, QLineEdit.ActionPosition.TrailingPosition)
        row.addWidget(self.build_run_button())
        self.form_l.addLayout(row)
        self.lbl_err = QLabel(); self.lbl_err.setProperty("role", "error"); self.lbl_err.hide()
        return row

    def build_run_button(self) -> QPushButton:
        b = QPushButton("開始"); b.setProperty("kind", "primary")
        b.setIcon(make_icon("play", "#FFFFFF", 12)); b.setIconSize(QSize(11, 11))
        b.setProperty("kind", "primary"); b.setFixedWidth(62)
        b.setFixedHeight(26)
        b.setStyleSheet("QPushButton{min-height:26px;max-height:26px;padding:0 8px;font-size:12px;}")
        b.setCursor(Qt.CursorShape.PointingHandCursor)
        b.setToolTip("開始（Enter）／停止（Esc）")
        b.clicked.connect(self.toggle)
        self.btn_run = b
        return b

    def build_output(self, stat_labels, placeholder) -> None:
        self.form_l.addWidget(self.lbl_err)
        self.stats = StatRow(stat_labels)
        self.root.addWidget(self.stats)
        self.progress = ThinProgress()
        self.root.addWidget(self.progress)
        out = QVBoxLayout(); out.setSpacing(5)
        head = QHBoxLayout(); head.setSpacing(4)
        self.pill = StatusPill(); self.pill.set_kind("idle")
        head.addWidget(self.pill)
        self.lbl_info = QLabel(""); self.lbl_info.setProperty("role", "dim")
        head.addWidget(self.lbl_info, 1)
        self.head_extra = head
        self.btn_copy = QPushButton("複製"); self.btn_copy.setProperty("kind", "ghost")
        self.btn_copy.setIcon(make_icon("copy", C["text2"], 14)); self.btn_copy.setIconSize(QSize(12, 12))
        self.btn_copy.setToolTip("複製全部結果文字")
        self.btn_copy.clicked.connect(self._copy_all)
        self.btn_clear = QPushButton("清除"); self.btn_clear.setProperty("kind", "ghost")
        self.btn_clear.setIcon(make_icon("trash", C["text2"], 14)); self.btn_clear.setIconSize(QSize(12, 12))
        self.btn_clear.clicked.connect(self.clear)
        for b in (self.btn_copy, self.btn_clear):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            head.addWidget(b)
        out.addLayout(head)
        self.log = LogView(placeholder)
        out.addWidget(self.log, 1)
        self.root.addLayout(out, 1)
        self.stats.reset()

    # ---- 帶入選單 ---------------------------------------------------------
    def _show_fill_menu(self):
        self._populate_fill()
        e = self.ed_target
        self.fill_menu.exec(e.mapToGlobal(e.rect().bottomRight()) - QPoint(self.fill_menu.sizeHint().width(), -2))

    def _populate_fill(self):
        m = self.fill_menu
        m.clear()
        st = self.ctx.get_status() or {}
        is_v6 = getattr(self, "proto_mode", "v4") == "v6"
        any_live = False
        if is_v6:
            ip6 = (st.get("ipv6_address") or "").strip()
            ll6 = (st.get("ipv6_link_local") or "").strip()
            gw6 = (st.get("ipv6_gateway") or "").strip()
            d6_1 = (st.get("ipv6_dns_primary") or "").strip()
            d6_2 = (st.get("ipv6_dns_secondary") or "").strip()
            items = [
                ("目前網卡 IPv6", ip6),
                ("本機 Link-Local", ll6 if ll6 and ll6 != ip6 else ""),
                ("IPv6 預設閘道", gw6),
                ("主 IPv6 DNS", d6_1),
                ("次 IPv6 DNS", d6_2),
            ]
            empty_msg = "（目前網卡無 IPv6 位址／閘道／DNS）"
        else:
            items = [
                ("目前網卡 IP", (st.get("ip_address") or "").strip()),
                ("預設閘道", (st.get("gateway") or "").strip()),
                ("主 DNS", (st.get("dns_primary") or "").strip()),
                ("次 DNS", (st.get("dns_secondary") or "").strip()),
            ]
            empty_msg = "（尚未讀取網卡狀態）"
        for label, v in items:
            if v:
                a = m.addAction(f"{label}　{v}")
                a.triggered.connect(lambda _=False, x=v: self.set_target(x))
                any_live = True
        if not any_live:
            a = m.addAction(empty_msg); a.setEnabled(False)
        rec = self.ctx.tools.get("recent_targets") or []
        if rec:
            m.addSeparator()
            h = m.addAction("最近使用"); h.setEnabled(False)
            for t in rec:
                a = m.addAction(t)
                a.triggered.connect(lambda _=False, x=t: self.set_target(x))

    def set_target(self, t: str):
        self.ed_target.setText(t)
        self.ed_target.setFocus()

    def _set_target_error(self, msg, soft=False):
        if soft and not self.ed_target.property("error"):
            return
        self.ed_target.setProperty("error", bool(msg))
        self.ed_target.style().unpolish(self.ed_target); self.ed_target.style().polish(self.ed_target)
        self.lbl_err.setText(f"✕  {msg}" if msg else "")
        self.lbl_err.setVisible(bool(msg))

    # ---- 執行控制 ---------------------------------------------------------
    @property
    def running(self) -> bool:
        return self._run is not None

    def toggle(self):
        self.stop() if self.running else self.start()

    def validate(self) -> Optional[str]:
        """子類別可擴充；回傳錯誤訊息或 None。"""
        return validate_host(self.ed_target.text())

    def build_job(self):                                  # -> fn(cancel, emit)
        raise NotImplementedError

    def start(self):
        if self.running:
            return
        err = self.validate()
        if err:
            self._set_target_error(err)
            self.ed_target.setFocus()
            return
        self._set_target_error(None)
        target = self.ed_target.text().strip()
        self.cfg["target"] = target
        self.save_inputs()
        self.ctx.remember_target(target)
        self.ctx.save()
        job = self.build_job()
        self._t0 = time.monotonic()
        self.on_start()
        self._run = ToolRun(job).start()
        self._set_running_ui(True)
        self._timer.start()
        self.runningChanged.emit(True)

    def stop(self):
        """立即停止：UI 馬上回到閒置；背景執行緒收到 cancel 後自行結束。"""
        if not self.running:
            return
        run = self._run
        run.stop()
        self._handle_batch(run.drain())
        self._finish(cancelled=True)

    def _poll(self):
        run = self._run
        if run is None:
            return
        done = run.done                       # 先讀 done 再 drain，避免漏掉最後幾筆
        evs = run.drain()
        if evs:
            self._handle_batch(evs)
        if done and not evs:
            self._finish(error=run.error)
        else:
            self.on_tick()

    def _handle_batch(self, evs):
        for ev in evs:
            self.handle(ev)
        self.after_batch()

    def _finish(self, cancelled=False, error=None):
        self._timer.stop()
        self._run = None
        self._set_running_ui(False)
        if error:
            self.log.add(seg(f"✕ {error}", C["danger"]))
            self.pill.set_kind("error")
        elif cancelled:
            self.pill.set_kind("stopped")
        else:
            self.pill.set_kind("done")
        self.on_finished(cancelled, error)
        self.runningChanged.emit(False)

    def _set_running_ui(self, on: bool):
        b = self.btn_run
        b.setText("停止" if on else "開始")
        b.setProperty("kind", "danger" if on else "primary")
        b.setIcon(make_icon("stop" if on else "play", "#FFFFFF", 12))
        b.style().unpolish(b); b.style().polish(b)
        for w in self.inputs():
            w.setEnabled(not on)
        self.btn_fill.setEnabled(not on)
        if on:
            self.pill.set_kind("running")

    def elapsed(self) -> float:
        return time.monotonic() - self._t0

    def clear(self):
        self.log.clear()
        if not self.running:
            self.stats.reset()
            self.progress.set_value(0, active=False)
            self.pill.set_kind("idle")
            self.lbl_info.setText("")
        self.on_clear()

    def _copy_all(self):
        t = self.log.toPlainText()
        if t:
            QApplication.clipboard().setText(t)
            QToolTip.showText(QCursor.pos(), "已複製全部結果", self.btn_copy)

    # ---- 子類別覆寫 -------------------------------------------------------
    def inputs(self) -> list:                 # 執行中要鎖住的輸入元件
        return [self.ed_target]

    def save_inputs(self):
        pass

    def on_start(self):
        pass

    def handle(self, ev: dict):
        pass

    def after_batch(self):
        pass

    def on_tick(self):
        pass

    def on_finished(self, cancelled: bool, error: Optional[str]):
        pass

    def on_clear(self):
        pass
