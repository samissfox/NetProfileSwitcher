# -*- coding: utf-8 -*-
"""主視窗：精簡狀態面板 + 2x3 快速切換 + 貼邊停靠。"""
from __future__ import annotations

import copy
import os
import shutil
import subprocess
import sys
from datetime import datetime
from typing import Optional

from PySide6.QtCore import QPoint, QRectF, QSize, Qt, QThread, QTimer, Signal
from PySide6.QtGui import QAction, QActionGroup, QColor, QKeySequence, QPainter, QPainterPath, QPen, QShortcut
from PySide6.QtWidgets import (QApplication, QFrame, QGridLayout, QHBoxLayout, QLabel, QMenu,
                             QMessageBox, QPushButton, QSizePolicy, QStackedWidget, QSystemTrayIcon, QVBoxLayout,
                             QWidget)

from .app import APP_AUTHOR
from .backend_interface import NetworkBackend
from .edge_dock import LEFT, NONE, RIGHT, EdgeDockController
from .theme import C, PANEL_W, RADIUS, font, qc
from .validators import mask_to_prefix
from .pages import ManualPage, PingPage, ScanPage, TracertPage
from .pages.base import ToolContext
from .widgets import (CopyLabel, DockStrip, ElideLabel, ProfileTile, ProtoSwitch, SegmentedTabs, StatusPill, Tag, TitleBar,
                      TitleButton, make_app_icon, make_icon, paint_icon, short_name, strip_label)


TAB_LABELS = ["切換", "手動設定", "Ping", "Tracert", "Port 掃描"]
TAB_ICONS = ["swap", "sliders", "pulse", "route", "scan"]


def launch_terminal(kind: str) -> None:
    """快速開啟獨立主控台視窗（CMD 或 Windows PowerShell），繼承目前權限且不阻塞 UI。"""
    k = (kind or "").strip().lower()
    if k == "cmd":
        exe = os.environ.get("COMSPEC") or shutil.which("cmd.exe") or "cmd.exe"
        cmd = [exe]
    elif k in ("ps", "powershell"):
        exe = shutil.which("powershell.exe") or r"C:\Windows\System32\WindowsPowerShell\v1.0\powershell.exe"
        cmd = [exe, "-NoLogo"]
    else:
        raise ValueError(f"不支援的終端機類型：{kind}")

    cwd = os.path.expanduser("~")
    if not cwd or not os.path.isdir(cwd):
        cwd = None
    flags = getattr(subprocess, "CREATE_NEW_CONSOLE", 0) if sys.platform == "win32" else 0
    subprocess.Popen(cmd, cwd=cwd, creationflags=flags, close_fds=True)

# =============================================================================
# 背景執行緒
# =============================================================================
class Worker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

    def __init__(self, fn, parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.succeeded.emit(self._fn())
        except Exception as e:  # noqa: BLE001 — 任何錯誤都要回報到 UI
            self.failed.emit(str(e) or e.__class__.__name__)


# =============================================================================
# 圓角面板（停靠時貼邊那側改成直角）
# =============================================================================
class Panel(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.dock_side = NONE
        self.setAttribute(Qt.WidgetAttribute.WA_StyledBackground, False)

    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        r = QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5)
        rad = RADIUS
        rl = 0 if self.dock_side == LEFT else rad      # 左側兩角
        rr = 0 if self.dock_side == RIGHT else rad     # 右側兩角
        path = QPainterPath()
        path.moveTo(r.left() + rl, r.top())
        path.lineTo(r.right() - rr, r.top())
        if rr: path.arcTo(QRectF(r.right() - 2 * rr, r.top(), 2 * rr, 2 * rr), 90, -90)
        path.lineTo(r.right(), r.bottom() - rr)
        if rr: path.arcTo(QRectF(r.right() - 2 * rr, r.bottom() - 2 * rr, 2 * rr, 2 * rr), 0, -90)
        path.lineTo(r.left() + rl, r.bottom())
        if rl: path.arcTo(QRectF(r.left(), r.bottom() - 2 * rl, 2 * rl, 2 * rl), 270, -90)
        path.lineTo(r.left(), r.top() + rl)
        if rl: path.arcTo(QRectF(r.left(), r.top(), 2 * rl, 2 * rl), 180, -90)
        path.closeSubpath()
        p.setPen(QPen(qc("tile_border_h") if self.dock_side != NONE else QColor("#263148"), 1))
        p.setBrush(qc("bg"))
        p.drawPath(path)


class WarnBox(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("WarnBox")
        self.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        lay = QHBoxLayout(self)
        lay.setContentsMargins(8, 6, 8, 6)
        lay.setSpacing(6)
        ic = QLabel()
        ic.setPixmap(make_icon("warning", C["warning"], 14).pixmap(14, 14))
        ic.setFixedSize(14, 14)
        ic.setAlignment(Qt.AlignmentFlag.AlignTop)
        lay.addWidget(ic, 0, Qt.AlignmentFlag.AlignTop)
        self.label = QLabel()
        self.label.setProperty("role", "warning")
        self.label.setWordWrap(True)
        self.label.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Minimum)
        lay.addWidget(self.label, 1)

    def set_text(self, t):
        self.label.setText(t)
        self.setVisible(bool(t))
        self.label.updateGeometry()
        self.updateGeometry()


# =============================================================================
# 主視窗
# =============================================================================
class MainWindow(QWidget):
    def __init__(self, backend: NetworkBackend, version: str = "4.10", demo: bool = False):
        super().__init__(None, Qt.WindowType.FramelessWindowHint | Qt.WindowType.Window)
        self.backend = backend
        self.version = version
        self.config = backend.load_config()
        self.settings = self.config["app_settings"]
        self.adapters: list[dict] = []
        self.status: dict = {}
        self.active_id: Optional[int] = None
        self._busy = False
        self._refreshing = False
        self._dhcp_reset = False
        self._switch_target: Optional[int] = None
        self._workers: list[Worker] = []
        self._placed = False
        self.proto_mode: str = "v6" if str(self.settings.get("ip_view_mode") or "v4").lower() == "v6" else "v4"

        self.setWindowTitle("網路設定快速切換")
        self.setWindowIcon(make_app_icon())
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)

        self.panel = Panel(self)
        self._build_ui(demo)
        self.strip = DockStrip(self)

        self.panel.setFixedWidth(PANEL_W)
        full = self._calc_panel_size()
        self.panel.setFixedSize(full)
        self.setFixedSize(full)

        self.dock = EdgeDockController(self, self.panel, self.strip,
                                       can_collapse=lambda: not self._busy and not self.tools_running())
        self.dock.sideChanged.connect(self._on_dock_side)
        self.dock.geometryCommitted.connect(self._save_placement)

        self._install_shortcuts()
        self._build_tray()
        self._auto_timer = QTimer(self)
        self._auto_timer.timeout.connect(self._on_auto_refresh_tick)
        self.apply_topmost()
        self._render_tiles()
        self.set_tab(int(self.settings.get("last_tab") or 0), save=False)
        self.set_auto_refresh(bool(self.settings.get("auto_refresh", True)), save=False)

    # ------------------------------------------------------------------ 分頁
    def set_tab(self, i: int, save: bool = True):
        i = max(0, min(i, self.stack.count() - 1))
        self.stack.setCurrentIndex(i)
        if self.nav.current() != i:
            self.nav.set_current(i)
        if i == 1:
            self.manual_page.sync_adapters(self.adapters, self.status)
        elif i >= 2:
            pg = self.tool_pages[i - 2]
            if not pg.running:
                pg.ed_target.setFocus()
                if not pg.ed_target.text() and i != 3:
                    if self.proto_mode == "v6":
                        hint_ip = (self.status.get("ipv6_gateway")
                                   or self.status.get("ipv6_address")
                                   or self.status.get("ipv6_link_local"))
                    else:
                        hint_ip = self.status.get("gateway")
                    if hint_ip:
                        pg.ed_target.setPlaceholderText(f"例如 {hint_ip}（可按「帶入」）")
        if hasattr(self, "dock"):
            self._sync_size()
        if save and self.settings.get("last_tab") != i:
            self.settings["last_tab"] = i
            self._save_config()

    def step_tab(self, d: int):
        self.set_tab((self.stack.currentIndex() + d) % self.stack.count())

    def tools_running(self) -> bool:
        manual_busy = bool(getattr(self, "manual_page", None) and self.manual_page.busy)
        return manual_busy or any(p.running for p in getattr(self, "tool_pages", []))

    def _on_tool_running(self, idx: int, on: bool):
        self.nav.set_running(idx, on)

    # ------------------------------------------------------------------ UI 建構
    def _build_ui(self, demo):
        root = QVBoxLayout(self.panel)
        root.setContentsMargins(1, 1, 1, 1)
        root.setSpacing(0)

        # ---- 標題列
        self.titlebar = TitleBar("網路設定快速切換", self)
        self.proto_badge = Tag("IPv4", "info")
        self.proto_badge.setFixedHeight(17)
        self.proto_badge.setToolTip("目前協議視圖（可點擊卡片右側 v4/v6 撥桿切換）")
        self.titlebar.layout().insertWidget(2, self.proto_badge)
        if demo:
            self.titlebar.badge.setText("DEMO")
            self.titlebar.badge.setStyleSheet(
                f"color:{C['warning']};border:1px solid #5A4718;border-radius:4px;"
                "padding:0 4px;font-size:9.5px;font-weight:700;")
            self.titlebar.badge.setToolTip("目前使用模擬後端（MockBackend），不會修改真實網卡")
            self.titlebar.badge.show()
        self.btn_pin = TitleButton("pin", "永遠保持最上層", checkable=True,
                                   on_icon="pin_on", on_color=C["primary_h"])
        self.btn_pin.setChecked(bool(self.settings.get("always_on_top")))
        self.btn_pin.toggled.connect(self.set_always_on_top)
        self.btn_dock = TitleButton("dock", "貼邊停靠（拖到螢幕左右邊緣也會自動停靠）")
        self.btn_dock.setPopupMode(self.btn_dock.ToolButtonPopupMode.InstantPopup)
        self.dock_menu = QMenu(self)
        self.act_left = self.dock_menu.addAction(make_icon("dock_left", C["text2"]), "停靠左側")
        self.act_right = self.dock_menu.addAction(make_icon("dock_right", C["text2"]), "停靠右側")
        self.dock_menu.addSeparator()
        self.act_undock = self.dock_menu.addAction(make_icon("undock", C["text2"]), "取消停靠（浮動視窗）")
        grp = QActionGroup(self)
        for a in (self.act_left, self.act_right, self.act_undock):
            a.setCheckable(True); grp.addAction(a)
        self.act_undock.setChecked(True)
        self.act_left.triggered.connect(lambda: self.dock.dock(LEFT, collapse=False))
        self.act_right.triggered.connect(lambda: self.dock.dock(RIGHT, collapse=False))
        self.act_undock.triggered.connect(lambda: self.dock.undock())
        self.btn_dock.setMenu(self.dock_menu)
        self.btn_min = TitleButton("minimize", "最小化")
        self.btn_min.clicked.connect(self.showMinimized)
        self.btn_close = TitleButton("close", "關閉", close=True)
        self.btn_close.clicked.connect(self.close)
        for b in (self.btn_pin, self.btn_dock, self.btn_min, self.btn_close):
            self.titlebar.add_button(b)
        root.addWidget(self.titlebar)

        body = QVBoxLayout()
        body.setContentsMargins(10, 2, 10, 8)
        body.setSpacing(8)
        root.addLayout(body)

        # ---- 分頁列 + 內容堆疊
        self.nav = SegmentedTabs(TAB_LABELS, icons=TAB_ICONS)
        self.nav.setToolTip("Ctrl+Tab / Ctrl+PgDn 下一頁，Ctrl+Shift+Tab / Ctrl+PgUp 上一頁")
        self.nav.btns[0].setToolTip("切換網路組別")
        self.nav.btns[1].setToolTip("手動設定網卡 IP、遮罩、閘道與 DNS")
        self.nav.btns[2].setToolTip("Ping 測試")
        self.nav.btns[3].setToolTip("追蹤路由（tracert）")
        self.nav.btns[4].setToolTip("掃描目標 IP 的開放 TCP Port")
        body.addWidget(self.nav)
        self.stack = QStackedWidget()
        body.addWidget(self.stack, 1)
        switch_page = QWidget()
        sw = QVBoxLayout(switch_page); sw.setContentsMargins(0, 0, 0, 0); sw.setSpacing(8)
        self.stack.addWidget(switch_page)

        # ---- 狀態卡
        card = QFrame(); card.setObjectName("Card")
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 11)
        cl.setSpacing(7)
        head = QHBoxLayout(); head.setSpacing(6)
        self.lbl_head = QLabel("目前組別"); self.lbl_head.setProperty("role", "muted")
        self.lbl_head.setMinimumHeight(20)
        head.addWidget(self.lbl_head)
        head.addStretch(1)
        self.btn_dhcp = QPushButton("恢復 DHCP")
        self.btn_dhcp.setObjectName("BtnRestoreDhcp")
        self.btn_dhcp.setProperty("kind", "mini")
        self.btn_dhcp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dhcp.setToolTip("一鍵清除目前顯示的這張網卡：取消固定 IP、DNS 與 VLAN，改回 DHCP 自動取得")
        self.btn_dhcp.clicked.connect(self.restore_dhcp)
        head.addWidget(self.btn_dhcp)
        self.pill = StatusPill()
        head.addWidget(self.pill)
        cl.addLayout(head)
        self.lbl_active = ElideLabel("—")
        self.lbl_active.setFont(font(15, 700))
        self.lbl_active.setMinimumHeight(24)
        cl.addWidget(self.lbl_active)
        self.warn = WarnBox()
        self.warn.hide()
        cl.addWidget(self.warn)
        div = QFrame(); div.setObjectName("Divider")
        cl.addWidget(div)

        g = QGridLayout(); g.setHorizontalSpacing(8); g.setVerticalSpacing(6)
        g.setColumnMinimumWidth(0, 36); g.setColumnStretch(1, 1)
        for row_idx in range(4):
            g.setRowMinimumHeight(row_idx, 22)

        def key(t):
            l = QLabel(t); l.setProperty("role", "key")
            l.setMinimumHeight(20)
            l.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
            return l

        # 網卡
        g.addWidget(key("網卡"), 0, 0)
        nic = QHBoxLayout(); nic.setSpacing(6); nic.setContentsMargins(0, 0, 0, 0)
        self.lbl_nic = QLabel("—"); self.lbl_nic.setFont(font(12.5, 600))
        self.lbl_nic.setMinimumHeight(20)
        self.lbl_nic.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        self.lbl_nic_desc = ElideLabel(""); self.lbl_nic_desc.setFont(font(11.5))
        self.lbl_nic_desc.setMinimumHeight(20)
        self.lbl_nic_desc.setStyleSheet(f"color:{C['muted']};")
        nic.addWidget(self.lbl_nic); nic.addWidget(self.lbl_nic_desc, 1)
        g.addLayout(nic, 0, 1, 1, 3)
        # IPv4 / IPv6
        self.lbl_ip_key = key("IPv4")
        g.addWidget(self.lbl_ip_key, 1, 0)
        ipr = QHBoxLayout(); ipr.setSpacing(6); ipr.setContentsMargins(0, 0, 0, 0)
        self.val_ip = CopyLabel("—")
        self.tag_ip = Tag("DHCP")
        ipr.addWidget(self.val_ip); ipr.addWidget(self.tag_ip); ipr.addStretch(1)
        g.addLayout(ipr, 1, 1, 1, 3)
        # 閘道 + VLAN
        g.addWidget(key("閘道"), 2, 0)
        self.val_gw = CopyLabel("—")
        g.addWidget(self.val_gw, 2, 1)
        vk = key("VLAN"); g.addWidget(vk, 2, 2)
        self.val_vlan = QLabel("—"); self.val_vlan.setFont(font(12.5, 600, mono=True))
        self.val_vlan.setMinimumWidth(36)
        self.val_vlan.setMinimumHeight(20)
        self.val_vlan.setAlignment(Qt.AlignmentFlag.AlignVCenter | Qt.AlignmentFlag.AlignLeft)
        g.addWidget(self.val_vlan, 2, 3)
        # DNS / DNS6
        self.lbl_dns_key = key("DNS")
        g.addWidget(self.lbl_dns_key, 3, 0)
        dr = QHBoxLayout(); dr.setSpacing(6); dr.setContentsMargins(0, 0, 0, 0)
        self.val_dns1 = CopyLabel("—")
        self.val_dns2 = CopyLabel("")
        self.val_dns2.setStyleSheet(f"color:{C['text2']};")
        self.val_dns2._base = f"color:{C['text2']};"
        self.tag_dns = Tag("自動")
        dr.addWidget(self.val_dns1); dr.addWidget(self.val_dns2); dr.addWidget(self.tag_dns)
        dr.addStretch(1)
        g.addLayout(dr, 3, 1, 1, 3)

        # 方案三：卡片右側內嵌直立 v4 / v6 分段撥桿
        self.proto_switch = ProtoSwitch(self.proto_mode, card)
        self.proto_switch.protoChanged.connect(lambda m: self.set_proto_mode(m, save=True))
        grid_row = QHBoxLayout()
        grid_row.setContentsMargins(0, 0, 0, 0)
        grid_row.setSpacing(8)
        grid_row.addLayout(g, 1)
        grid_row.addWidget(self.proto_switch)
        cl.addLayout(grid_row)
        sw.addWidget(card)

        # ---- 快速切換標頭
        sh = QHBoxLayout(); sh.setSpacing(4); sh.setContentsMargins(2, 2, 0, 0)
        st = QLabel("快速切換"); st.setProperty("role", "section")
        sh.addWidget(st)
        hint = QLabel("Ctrl+1~6"); hint.setProperty("role", "dim")
        sh.addSpacing(3); sh.addWidget(hint)
        sh.addStretch(1)

        # 快速開啟終端機（CMD / PowerShell）
        self.btn_cmd = QPushButton("CMD")
        self.btn_cmd.setObjectName("BtnQuickCmd")
        self.btn_cmd.setFont(font(10.5, 700, mono=True))
        self.btn_cmd.setFixedHeight(22)
        self.btn_cmd.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_cmd.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_cmd.setToolTip("快速開啟命令提示字元 (CMD)")
        self.btn_cmd.setStyleSheet(
            f"QPushButton{{background:{C['tile']};border:1px solid {C['tile_border']};border-radius:5px;"
            f"color:{C['text2']};padding:0 6px;min-height:0;}}"
            f"QPushButton:hover{{background:{C['tile_hover']};border-color:{C['primary']};color:{C['text']};}}"
            f"QPushButton:pressed{{background:{C['field']};}}"
        )
        self.btn_cmd.clicked.connect(lambda: self.open_terminal("cmd"))

        self.btn_ps = QPushButton("PS")
        self.btn_ps.setObjectName("BtnQuickPs")
        self.btn_ps.setFont(font(10.5, 700, mono=True))
        self.btn_ps.setFixedHeight(22)
        self.btn_ps.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_ps.setFocusPolicy(Qt.FocusPolicy.NoFocus)
        self.btn_ps.setToolTip("快速開啟 Windows PowerShell")
        self.btn_ps.setStyleSheet(
            f"QPushButton{{background:#13203A;border:1px solid #26406E;border-radius:5px;"
            f"color:#7CC4FA;padding:0 6px;min-height:0;}}"
            f"QPushButton:hover{{background:#1B2E52;border-color:{C['primary']};color:#FFFFFF;}}"
            f"QPushButton:pressed{{background:#0F1A30;}}"
        )
        self.btn_ps.clicked.connect(lambda: self.open_terminal("powershell"))
        sh.addWidget(self.btn_cmd)
        sh.addWidget(self.btn_ps)
        sh.addSpacing(4)

        self.btn_auto = QPushButton(" 自動")
        self.btn_auto.setCheckable(True)
        self.btn_auto.setChecked(bool(self.settings.get("auto_refresh", True)))
        self.btn_auto.setProperty("kind", "ghost")
        self.btn_auto.setToolTip("自動刷新網卡狀態（每 3 秒背景偵測連線、IP、DNS 與 VLAN 變化）")
        self.btn_auto.toggled.connect(lambda on: self.set_auto_refresh(on, save=True))
        self.btn_refresh = QPushButton(" 重新讀取")
        self.btn_refresh.setIcon(make_icon("refresh", C["text2"], 14)); self.btn_refresh.setIconSize(QSize(13, 13))
        self.btn_refresh.setProperty("kind", "ghost")
        self.btn_refresh.setToolTip("重新讀取網卡狀態（F5）")
        self.btn_refresh.clicked.connect(lambda: self.refresh())
        self.btn_edit = QPushButton(" 編輯")
        self.btn_edit.setIcon(make_icon("gear", C["text2"], 14)); self.btn_edit.setIconSize(QSize(13, 13))
        self.btn_edit.setProperty("kind", "ghost")
        self.btn_edit.setToolTip("編輯 6 組設定（Ctrl+E）")
        self.btn_edit.clicked.connect(self.open_editor)
        for b in (self.btn_auto, self.btn_refresh, self.btn_edit):
            b.setCursor(Qt.CursorShape.PointingHandCursor)
            sh.addWidget(b)
        sw.addLayout(sh)

        # ---- 2x3 磚
        grid = QGridLayout(); grid.setSpacing(6)
        self.tiles: list[ProfileTile] = []
        for i, p in enumerate(self.config["profiles"][:6]):
            t = ProfileTile(p)
            t.clicked.connect(lambda _=False, pid=p["id"]: self.switch_to(pid))
            grid.addWidget(t, i // 2, i % 2)
            self.tiles.append(t)
        sw.addLayout(grid)
        sw.addStretch(1)

        # ---- 手動設定頁（切換頁旁邊）
        self.manual_page = ManualPage(self.backend)
        self.stack.addWidget(self.manual_page)
        self.manual_page.busyChanged.connect(lambda on: self._on_tool_running(1, on))
        self.manual_page.applied.connect(self._on_manual_applied)
        self.manual_page.protoChanged.connect(lambda m: self.set_proto_mode(m, save=True))

        # ---- 網路工具頁
        self.tool_ctx = ToolContext(self.backend, self.settings, lambda: self.status, self._save_config)
        self.tool_pages = [PingPage(self.tool_ctx), TracertPage(self.tool_ctx), ScanPage(self.tool_ctx)]
        for i, pg in enumerate(self.tool_pages, start=2):
            self.stack.addWidget(pg)
            pg.runningChanged.connect(lambda on, idx=i: self._on_tool_running(idx, on))
            if hasattr(pg, "protoChanged"):
                pg.protoChanged.connect(lambda m: self.set_proto_mode(m, save=True))
        self.nav.currentChanged.connect(self.set_tab)
        self.set_proto_mode(self.proto_mode, save=False)

        # ---- 頁尾
        foot = QFrame(); foot.setObjectName("Footer")
        fl = QHBoxLayout(foot); fl.setContentsMargins(12, 0, 12, 0); fl.setSpacing(6)
        foot.setFixedHeight(26)
        self.lbl_updated = QLabel("狀態尚未讀取"); self.lbl_updated.setProperty("role", "dim")
        fl.addWidget(self.lbl_updated)
        fl.addStretch(1)
        self.lbl_author = QLabel(APP_AUTHOR)
        self.lbl_author.setObjectName("AuthorLabel")
        self.lbl_author.setProperty("role", "dim")
        self.lbl_author.setToolTip(f"作者：{APP_AUTHOR}")
        fl.addWidget(self.lbl_author)
        sep_author = QLabel("·"); sep_author.setProperty("role", "dim"); fl.addWidget(sep_author)
        self.lbl_version = QLabel(f"v{self.version}")
        self.lbl_version.setObjectName("VersionLabel")
        self.lbl_version.setProperty("role", "dim")
        self.lbl_version.setToolTip(f"版本 {self.version}")
        fl.addWidget(self.lbl_version)
        sep = QLabel("·"); sep.setProperty("role", "dim"); fl.addWidget(sep)
        path = getattr(self.backend, "config_path", "") or "config.json"
        self.lbl_path = ElideLabel(path, mode=Qt.TextElideMode.ElideMiddle)
        self.lbl_path.setProperty("role", "dim")
        self.lbl_path.setFont(font(10.5))
        self.lbl_path.setToolTip(f"設定檔：{path}")
        self.lbl_path.setFixedWidth(min(108, self.lbl_path.fontMetrics().horizontalAdvance(path) + 4))
        self.lbl_path.setSizePolicy(QSizePolicy.Policy.Fixed, QSizePolicy.Policy.Preferred)
        fl.addWidget(self.lbl_path)
        root.addWidget(foot)

    def _install_shortcuts(self):
        for i in range(1, 7):
            sc = QShortcut(QKeySequence(f"Ctrl+{i}"), self)
            sc.activated.connect(lambda pid=i: self.switch_to(pid))
        sc_f5 = QShortcut(QKeySequence("F5"), self)
        sc_f5.activated.connect(self.refresh)
        sc_r = QShortcut(QKeySequence("Ctrl+R"), self)
        sc_r.activated.connect(self.refresh)
        sc_e = QShortcut(QKeySequence("Ctrl+E"), self)
        sc_e.activated.connect(self.open_editor)
        for seq, d in (("Ctrl+Tab", 1), ("Ctrl+PgDown", 1), ("Ctrl+Shift+Tab", -1),
                       ("Ctrl+Backtab", -1), ("Ctrl+PgUp", -1)):
            sc_t = QShortcut(QKeySequence(seq), self)
            sc_t.activated.connect(lambda d=d: self.step_tab(d))

    def _build_tray(self):
        self.tray = None
        if not QSystemTrayIcon.isSystemTrayAvailable():
            return
        self.tray = QSystemTrayIcon(make_app_icon(), self)
        self.tray_menu = QMenu()
        self.tray.setContextMenu(self.tray_menu)
        self.tray.activated.connect(self._on_tray)
        self._rebuild_tray_menu()
        self.tray.show()

    def _rebuild_tray_menu(self):
        if not self.tray:
            return
        m = self.tray_menu
        m.clear()
        hdr = m.addAction("快速切換"); hdr.setEnabled(False)
        for p in self.config["profiles"][:6]:
            a = m.addAction(f"{p['id']}.  {short_name(p['name'])}")
            a.setCheckable(True); a.setChecked(p["id"] == self.active_id)
            a.setEnabled(not self._busy)
            a.triggered.connect(lambda _=False, pid=p["id"]: self.switch_to(pid))
        m.addSeparator()
        m.addAction("重新讀取狀態", self.refresh)
        auto_action = m.addAction("自動刷新狀態")
        auto_action.setCheckable(True)
        auto_action.setChecked(bool(self.settings.get("auto_refresh", True)))
        auto_action.toggled.connect(lambda on: self.set_auto_refresh(on, save=True))
        dhcp_action = m.addAction("恢復 DHCP", self.restore_dhcp)
        dhcp_action.setEnabled(not self._busy)
        m.addAction("顯示主視窗", self._show_from_tray)
        m.addSeparator()
        m.addAction("結束", QApplication.instance().quit)
        name = next((p["name"] for p in self.config["profiles"] if p["id"] == self.active_id), "未匹配")
        self.tray.setToolTip(f"網路設定快速切換\n目前：{name}")
        dot = C["success"] if self.active_id else C["warning"]
        if self._busy: dot = C["primary_h"]
        self.tray.setIcon(make_app_icon(dot))

    def _on_tray(self, reason):
        if reason in (QSystemTrayIcon.ActivationReason.Trigger, QSystemTrayIcon.ActivationReason.DoubleClick):
            self._show_from_tray()

    def _show_from_tray(self):
        self.showNormal(); self.raise_(); self.activateWindow()
        if self.dock.docked:
            self.dock.expand()

    # ------------------------------------------------------------------ 位置 / 停靠
    def restore_placement(self):
        """顯示後呼叫：還原上次位置與停靠狀態。"""
        from PySide6.QtGui import QGuiApplication
        pos = self.settings.get("window_pos")
        if pos and any(s.availableGeometry().contains(QPoint(*pos)) for s in QGuiApplication.screens()):
            self.move(QPoint(*pos))
        else:
            a = (self.screen() or QGuiApplication.primaryScreen()).availableGeometry()
            self.move(a.center() - self.rect().center())
        side = self.settings.get("dock_side", NONE)
        if side in (LEFT, RIGHT):
            self.dock.dock(side, collapse=True, center_y=self.settings.get("dock_center_y"))
        self._placed = True

    def _save_placement(self):
        self.settings["dock_side"] = self.dock.side
        if self.dock.docked:
            self.settings["dock_center_y"] = self.dock.center_y
        else:
            self.settings["window_pos"] = [self.x(), self.y()]
        self._save_config()

    def _on_dock_side(self, side):
        self.panel.dock_side = side
        self.panel.update()
        {LEFT: self.act_left, RIGHT: self.act_right}.get(side, self.act_undock).setChecked(True)
        self.btn_dock.setIcon(make_icon({LEFT: "dock_left", RIGHT: "dock_right"}.get(side, "dock"),
                                        C["primary_h"] if side != NONE else C["text2"]))
        self.apply_topmost()

    # 拖曳 → 交給停靠控制器（含吸附判斷）
    def drag_begin(self, g): self.dock.drag_begin(g)
    def drag_move(self, g): self.dock.drag_move(g)
    def drag_end(self, g): self.dock.drag_end(g)

    def set_always_on_top(self, on: bool):
        self.settings["always_on_top"] = bool(on)
        self.apply_topmost()
        self._save_config()

    def apply_topmost(self):
        """always_on_top 勾選，或停靠中 → 置頂。盡量不重建視窗（避免閃爍）。"""
        on = bool(self.settings.get("always_on_top")) or self.dock.docked if hasattr(self, "dock") \
            else bool(self.settings.get("always_on_top"))
        h = self.windowHandle()
        if h is None:
            self.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, on)
            return
        h.setFlag(Qt.WindowType.WindowStaysOnTopHint, on)
        if sys.platform == "win32":
            try:
                import ctypes
                HWND_TOPMOST, HWND_NOTOPMOST = -1, -2
                SWP = 0x0001 | 0x0002 | 0x0010   # NOSIZE | NOMOVE | NOACTIVATE
                ctypes.windll.user32.SetWindowPos(int(self.winId()),
                                                  HWND_TOPMOST if on else HWND_NOTOPMOST,
                                                  0, 0, 0, 0, SWP)
            except Exception:
                pass

    def showEvent(self, e):
        super().showEvent(e)
        QTimer.singleShot(0, self.apply_topmost)

    def closeEvent(self, e):
        if self._busy or (getattr(self, "manual_page", None) and self.manual_page.busy):
            QMessageBox.information(self, "請稍候", "正在切換網路設定，完成後再關閉。")
            e.ignore(); return
        if hasattr(self, "_auto_timer"):
            self._auto_timer.stop()
        for pg in self.tool_pages:
            if pg.running:
                pg.stop()
            pg.save_inputs()
        self._save_placement()
        if self.tray:
            self.tray.hide()
        e.accept()
        QApplication.instance().quit()

    def _calc_panel_size(self) -> QSize:
        lay = self.panel.layout()
        lay.invalidate()
        lay.activate()
        h = lay.totalHeightForWidth(PANEL_W) if lay.hasHeightForWidth() else lay.sizeHint().height()
        h = max(h, lay.minimumSize().height(), lay.sizeHint().height())
        return QSize(PANEL_W, h)

    def _sync_size(self):
        """內容高度變化（警告列或切換分頁）時調整視窗大小，避免任何字元遭壓縮裁切。"""
        self.panel.setMinimumHeight(0); self.panel.setMaximumHeight(16777215)
        size = self._calc_panel_size()
        if size != self.dock.full_size:
            self.dock.set_full_size(size)

    # ------------------------------------------------------------------ 狀態讀取
    def _preferred_adapters(self) -> list[str]:
        candidates: list[str] = []
        want = (self.settings.get("monitored_adapter") or "").strip()
        if want:
            candidates.append(want)
        last = next(
            (p for p in self.config["profiles"] if p["id"] == self.settings.get("last_active_profile_id")),
            None,
        )
        last_name = (last.get("adapter_name") or "").strip() if last else ""
        if last_name and last_name not in candidates:
            candidates.append(last_name)
        return candidates

    def _pick_adapter(self, adapters) -> str:
        names = [a["name"] for a in adapters]
        for candidate in self._preferred_adapters():
            if candidate in names:
                return candidate
        con = [a["name"] for a in adapters if a.get("connected")]
        want = self.settings.get("monitored_adapter")
        return (con or names or [want or ""])[0]

    def set_auto_refresh(self, on: bool, save: bool = True):
        """開關網卡狀態背景自動刷新（原生 Win32 查詢 < 2ms，僅有變化時重繪）。"""
        enabled = bool(on)
        interval = max(1000, min(60000, int(self.settings.get("auto_refresh_interval_ms") or 3000)))
        self.settings["auto_refresh"] = enabled
        self.settings["auto_refresh_interval_ms"] = interval
        if hasattr(self, "btn_auto") and self.btn_auto.isChecked() != enabled:
            self.btn_auto.blockSignals(True)
            self.btn_auto.setChecked(enabled)
            self.btn_auto.blockSignals(False)
        if hasattr(self, "btn_auto"):
            sec = interval / 1000
            sec_txt = f"{int(sec)}" if sec.is_integer() else f"{sec:.1f}"
            self.btn_auto.setText(" 自動:開" if enabled else " 自動:關")
            self.btn_auto.setToolTip(
                f"自動刷新已開啟（每 {sec_txt} 秒自動偵測網卡變化）"
                if enabled
                else "自動刷新已關閉（按一下即可啟用）"
            )
        if hasattr(self, "_auto_timer"):
            if enabled:
                self._auto_timer.start(interval)
            else:
                self._auto_timer.stop()
        self._rebuild_tray_menu()
        if save:
            self._save_config()

    def _on_auto_refresh_tick(self):
        if self._busy or self._refreshing or (getattr(self, "manual_page", None) and self.manual_page.busy):
            return
        self.refresh(auto=True)

    def refresh(self, sync: bool = False, auto: bool = False):
        if self._busy and not sync:
            return
        if self._refreshing and not sync:
            return
        if auto and getattr(self, "manual_page", None) and self.manual_page.busy:
            return
        self._refreshing = True
        if not auto:
            self.pill.set_kind("refreshing")
            self.btn_refresh.setEnabled(False)
        preferred = self._preferred_adapters()

        def job():
            return self.backend.refresh_state(preferred)

        if sync:
            try:
                self._on_status(job(), auto=auto)
            except Exception as e:  # noqa: BLE001
                self._on_status_error(str(e), auto=auto)
            return
        self._run(
            job,
            lambda res: self._on_status(res, auto=auto),
            lambda msg: self._on_status_error(msg, auto=auto),
        )

    def _on_status(self, res, auto: bool = False):
        self._refreshing = False
        adapters, status = res
        new_active = self.backend.detect_active_profile(
            status, self.config["profiles"], self.settings.get("last_active_profile_id"))
        if auto and adapters == self.adapters and status == self.status and new_active == self.active_id:
            return
        self.adapters, self.status = adapters, status
        self.btn_refresh.setEnabled(not self._busy)
        self.active_id = new_active
        self.manual_page.sync_adapters(self.adapters, self.status)
        self._render_status()

    def _on_manual_applied(self, adapter_name: str, res):
        if adapter_name:
            self.settings["monitored_adapter"] = adapter_name
            self._save_config()
        if not self._apply_returned_status(res):
            self.refresh()

    def _on_status_error(self, msg, auto: bool = False):
        self._refreshing = False
        if auto:
            return
        self.btn_refresh.setEnabled(not self._busy)
        self.pill.set_kind("unknown", "讀取失敗")
        self.warn.set_text(f"無法讀取網卡狀態：{msg}")
        self._sync_size()

    def _warning_text(self) -> str:
        names = {a["name"] for a in self.adapters}
        msgs = []
        want = self.settings.get("monitored_adapter")
        if want and names and want not in names:
            msgs.append(f"監控網卡「{want}」不在系統中，改為顯示「{self.status.get('adapter_name', '')}」。")
        missing = [p for p in self.config["profiles"][:6] if p.get("adapter_name") not in names]
        if names and missing:
            if len(missing) == 1:
                p = missing[0]
                msgs.append(f"組別 {p['id']} 的網卡「{p.get('adapter_name')}」目前不在系統中，"
                            "套用前請至「編輯組別」改成實際網卡。")
            else:
                ids = "、".join(str(p["id"]) for p in missing)
                msgs.append(f"組別 {ids} 的目標網卡不在系統中，請至「編輯組別」修正。")
        if self.status.get("warning"):
            msgs.append(self.status["warning"])
        return "\n".join(msgs)

    def set_proto_mode(self, mode: str, save: bool = True):
        """全域同步方案三側邊撥桿（v4 / v6）到主畫面、手動設定與工具分頁。"""
        target = "v6" if mode == "v6" else "v4"
        self.proto_mode = target
        self.settings["ip_view_mode"] = target
        if hasattr(self, "proto_badge"):
            self.proto_badge.setText("IPv6" if target == "v6" else "IPv4")
            self.proto_badge.set_kind("teal" if target == "v6" else "info")
        if hasattr(self, "proto_switch"):
            self.proto_switch.set_mode(target, emit=False)
        if hasattr(self, "manual_page") and hasattr(self.manual_page, "set_proto_mode"):
            self.manual_page.set_proto_mode(target)
        for pg in getattr(self, "tool_pages", ()):
            if hasattr(pg, "set_proto_mode"):
                pg.set_proto_mode(target)
        if hasattr(self, "lbl_updated"):
            self._render_status()
        if save:
            self._save_config()

    def _render_status(self):
        st = self.status or {}
        prof = next((p for p in self.config["profiles"] if p["id"] == self.active_id), None)
        if self._busy and self._dhcp_reset:
            self.lbl_head.setText("正在清除")
            self.lbl_active.setText("恢復 DHCP")
            self.lbl_active.setStyleSheet(f"color:{C['warning']};")
            self.pill.set_kind("switching")
        elif self._busy:
            tgt = next((p for p in self.config["profiles"] if p["id"] == self._switch_target), None)
            self.lbl_head.setText("正在切換至")
            self.lbl_active.setText(tgt["name"] if tgt else "…")
            self.lbl_active.setStyleSheet(f"color:{C['primary_h']};")
            self.pill.set_kind("switching")
        else:
            self.lbl_head.setText("目前組別")
            if prof:
                self.lbl_active.setText(prof["name"])
                self.lbl_active.setStyleSheet(f"color:{C['success']};")
            else:
                self.lbl_active.setText("未匹配 / 手動或 DHCP")
                self.lbl_active.setStyleSheet(f"color:{C['warning']};")
            self.pill.set_kind("connected" if st.get("connected") else "disconnected")
        self.lbl_active.setToolTip(self.lbl_active.full_text())

        self.lbl_nic.setText(st.get("adapter_name") or "—")
        self.lbl_nic_desc.setText(st.get("description") or "")
        self.lbl_nic.setToolTip(f"{st.get('adapter_name', '')}\n{st.get('description', '')}")
        self.lbl_nic_desc.setToolTip(self.lbl_nic.toolTip())

        if self.proto_mode == "v6":
            self.lbl_ip_key.setText("IPv6")
            self.lbl_dns_key.setText("DNS6")
            ip6 = (st.get("ipv6_address") or "").strip()
            ll6 = (st.get("ipv6_link_local") or "").strip()
            pf6 = int(st.get("ipv6_prefix") or 0)
            if ip6:
                full6 = f"{ip6}/{pf6}" if pf6 else ip6
                disp6 = full6 if len(full6) <= 23 else (f"{ip6[:17]}…/{pf6}" if pf6 else f"{ip6[:21]}…")
                tip6 = f"IPv6：{full6}" + (f"\nLink-Local：{ll6}" if ll6 else "")
                self.val_ip.set_value(disp6, ip6, tip6)
                self.tag_ip.setText("SLAAC" if st.get("ipv6_dhcp_enabled", True) else "固定")
                self.tag_ip.set_kind("teal" if st.get("ipv6_dhcp_enabled", True) else "neutral")
            elif ll6:
                disp_ll = ll6 if len(ll6) <= 23 else f"{ll6[:21]}…"
                self.val_ip.set_value(disp_ll, ll6, f"Link-Local：{ll6}（無全域 IPv6）")
                self.tag_ip.setText("本機")
                self.tag_ip.set_kind("neutral")
            else:
                self.val_ip.set_value("未取得 IPv6", "")
                self.tag_ip.setText("自動" if st.get("ipv6_dhcp_enabled", True) else "固定")
                self.tag_ip.set_kind("teal" if st.get("ipv6_dhcp_enabled", True) else "neutral")
            gw6 = (st.get("ipv6_gateway") or "").strip()
            disp_gw6 = gw6 if len(gw6) <= 20 else f"{gw6[:18]}…"
            self.val_gw.set_value(disp_gw6 or "—", gw6, f"IPv6 閘道：{gw6}" if gw6 else (f"Link-Local：{ll6}" if ll6 else ""))
            v = st.get("vlan_id")
            self.val_vlan.setText("N/A" if v is None else (str(v) if v else "0"))
            self.val_vlan.setStyleSheet(f"color:{C['muted'] if v is None or v == 0 else C['text']};")
            self.val_vlan.setToolTip("網卡不支援 VLAN 或無法讀取" if v is None else
                                     ("未啟用 VLAN Tag" if not v else f"VLAN ID {v}"))
            d6_1 = (st.get("ipv6_dns_primary") or "").strip()
            d6_2 = (st.get("ipv6_dns_secondary") or "").strip()
            disp_d6_1 = d6_1 if len(d6_1) <= 22 else f"{d6_1[:20]}…"
            self.val_dns1.set_value(disp_d6_1 or "—", d6_1, f"主 IPv6 DNS：{d6_1}" + (f"\n次 IPv6 DNS：{d6_2}" if d6_2 else ""))
            self.val_dns2.set_value("", d6_2, "次 IPv6 DNS")
            self.val_dns2.setVisible(False)
            self.tag_dns.setText("自動" if st.get("ipv6_dns_dhcp", True) else "固定")
            self.tag_dns.set_kind("teal" if st.get("ipv6_dns_dhcp", True) else "neutral")
            self.tag_dns.setVisible(True)
        else:
            self.lbl_ip_key.setText("IPv4")
            self.lbl_dns_key.setText("DNS")
            ip, mask = st.get("ip_address") or "", st.get("subnet_mask") or ""
            if ip:
                pf = mask_to_prefix(mask)
                self.val_ip.set_value(f"{ip} / {mask}" if mask else ip, ip,
                                      f"{ip}/{pf}" if pf is not None else ip)
            else:
                self.val_ip.set_value("未取得 IP", "")
            self.tag_ip.setText("DHCP" if st.get("dhcp_enabled") else "固定")
            self.tag_ip.set_kind("info" if st.get("dhcp_enabled") else "neutral")
            gw = st.get("gateway") or ""
            self.val_gw.set_value(gw or "—", gw)
            v = st.get("vlan_id")
            self.val_vlan.setText("N/A" if v is None else (str(v) if v else "0"))
            self.val_vlan.setStyleSheet(f"color:{C['muted'] if v is None or v == 0 else C['text']};")
            self.val_vlan.setToolTip("網卡不支援 VLAN 或無法讀取" if v is None else
                                     ("未啟用 VLAN Tag" if not v else f"VLAN ID {v}"))
            d1, d2 = st.get("dns_primary") or "", st.get("dns_secondary") or ""
            self.val_dns1.set_value(d1 or "—", d1, "主 DNS")
            self.val_dns2.set_value(f"· {d2}" if d2 else "", d2, "次 DNS")
            self.val_dns2.setVisible(bool(d2))
            self.tag_dns.setText("自動" if st.get("dns_dhcp") else "固定")
            self.tag_dns.set_kind("info" if st.get("dns_dhcp") else "neutral")
            self.tag_dns.setVisible("dns_dhcp" in st)

        self.warn.set_text(self._warning_text())
        dot = C["success"] if st.get("connected") else C["danger"]
        self.lbl_updated.setText(f'<span style="color:{dot}">●</span>&nbsp;狀態已更新 '
                                 f'{datetime.now():%H:%M:%S}')
        self._render_tiles()
        self._render_strip()
        self._rebuild_tray_menu()
        self._sync_size()

    def _render_tiles(self):
        for t, p in zip(self.tiles, self.config["profiles"][:6]):
            t.set_proto_mode(self.proto_mode)
            t.set_profile(p)
            t.set_active(p["id"] == self.active_id and not self._busy)
            t.set_loading(self._busy and p["id"] == self._switch_target)
            t.setEnabled(not self._busy)

    def _render_strip(self):
        prof = next((p for p in self.config["profiles"] if p["id"] == self.active_id), None)
        st = self.status or {}
        if self._busy and self._dhcp_reset:
            self.strip.set_info("switching", "–", "恢復 DHCP",
                                "正在清除目前網卡的固定設定，並改回 DHCP")
            return
        if self._busy:
            state = "switching"
            prof = next((p for p in self.config["profiles"] if p["id"] == self._switch_target), prof)
        elif not st.get("connected"):
            state = "disconnected"
        else:
            state = "matched" if prof else "unmatched"
        tip = (f"{prof['name'] if prof else '未匹配 / 手動或 DHCP'}\n"
               f"{st.get('ip_address') or '未取得 IP'}  ·  {st.get('adapter_name', '')}\n滑鼠移入展開")
        self.strip.set_info(state, prof["id"] if prof else "–",
                            strip_label(prof["name"]) if prof else "未匹配", tip)

    # ------------------------------------------------------------------ 切換
    def _profile(self, pid):
        return next((p for p in self.config["profiles"] if p["id"] == pid), None)

    def switch_to(self, pid: int):
        if self._busy:
            return
        prof = self._profile(pid)
        if not prof:
            return
        self._dhcp_reset = False
        self._set_busy(True, pid)
        target = copy.deepcopy(prof)
        self._run(lambda: self.backend.apply_profile(target),
                  lambda res: self._on_applied(pid, res),
                  lambda msg: self._on_apply_failed(pid, msg))

    def _set_busy(self, busy, pid=None):
        self._busy = busy
        self._switch_target = pid if busy else None
        if not busy:
            self._dhcp_reset = False
        for w in (self.btn_edit, self.btn_refresh, self.btn_dhcp):
            w.setEnabled(not busy)
        self._render_status()

    def restore_dhcp(self):
        if self._busy:
            return
        name = (self.status or {}).get("adapter_name") or ""
        if not name.strip():
            self._msg(QMessageBox.Icon.Warning, "無法恢復 DHCP",
                      "目前沒有可清除的網卡。請先按「重新讀取」。")
            return
        self._dhcp_reset = True
        self._set_busy(True, None)
        self._run(lambda: self.backend.restore_dhcp(name),
                  self._on_dhcp_done,
                  self._on_dhcp_failed)

    def _apply_returned_status(self, res) -> bool:
        new_status = (res or {}).get("status")
        if not (isinstance(new_status, dict) and new_status.get("adapter_name") and self.adapters):
            return False
        target_cf = new_status["adapter_name"].casefold()
        updated = [
            {**item, "connected": bool(new_status.get("connected"))}
            if item.get("name", "").casefold() == target_cf
            else item
            for item in self.adapters
        ]
        self._on_status((updated, new_status))
        return True

    def _on_dhcp_done(self, res):
        name = (self.status or {}).get("adapter_name") or ""
        if name:
            self.settings["monitored_adapter"] = name
            self._save_config()
        self._set_busy(False)
        if not self._apply_returned_status(res):
            self.refresh()
        warns = (res or {}).get("warnings") or []
        if warns:
            self._msg(QMessageBox.Icon.Warning, "已恢復 DHCP（含警告）", "\n\n".join(warns))

    def _on_dhcp_failed(self, msg):
        self._set_busy(False)
        self.refresh()
        self._msg(QMessageBox.Icon.Critical, "恢復 DHCP 失敗", str(msg))

    def _on_applied(self, pid, res):
        self.settings["last_active_profile_id"] = pid
        prof = self._profile(pid)
        if prof and prof.get("adapter_name"):
            self.settings["monitored_adapter"] = prof["adapter_name"]
        self._save_config()
        self._set_busy(False)
        if not self._apply_returned_status(res):
            self.refresh()
        warns = (res or {}).get("warnings") or []
        if warns:
            self._msg(QMessageBox.Icon.Warning, "已套用（含警告）", "\n\n".join(warns))

    def _on_apply_failed(self, pid, msg):
        self._set_busy(False)
        self.refresh()
        p = self._profile(pid)
        self._msg(QMessageBox.Icon.Critical, "切換失敗",
                  f"無法套用「{p['name'] if p else pid}」。\n\n{msg}")

    def _msg(self, icon, title, text):
        box = QMessageBox(icon, title, text, QMessageBox.StandardButton.Ok, self)
        box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
        box.exec()

    def _run(self, fn, ok, fail):
        w = Worker(fn, self)
        w.succeeded.connect(ok)
        w.failed.connect(fail)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    # ------------------------------------------------------------------ 快速終端機
    def open_terminal(self, kind: str) -> bool:
        """從快速切換頁一鍵開啟 CMD 或 PowerShell。"""
        label = "CMD" if (kind or "").strip().lower() == "cmd" else "PowerShell"
        try:
            launch_terminal(kind)
            self.lbl_updated.setText(f"已開啟 {label} {datetime.now().strftime('%H:%M:%S')}")
            return True
        except Exception as e:
            self._msg(QMessageBox.Icon.Warning, f"無法開啟 {label}", str(e))
            return False

    # ------------------------------------------------------------------ 編輯
    def open_editor(self, index: int = None):
        if self._busy:
            return
        from .profile_dialog import ProfileDialog
        idx = index if index is not None else max(0, (self.active_id or 1) - 1)
        dlg = ProfileDialog(self.config["profiles"], self.adapters, start_index=idx,
                            parent=self, initial_proto=self.proto_mode)
        dlg.place_near(self)
        if dlg.exec() and dlg.result_profiles is not None:
            self.config["profiles"][:6] = dlg.result_profiles
            self._save_config()
            self.active_id = self.backend.detect_active_profile(
                self.status, self.config["profiles"], self.settings.get("last_active_profile_id"))
            self._render_status()
            if dlg.apply_id:
                self.switch_to(dlg.apply_id)

    def _save_config(self):
        try:
            self.backend.save_config(self.config)
        except Exception as e:  # noqa: BLE001
            self._msg(QMessageBox.Icon.Warning, "無法儲存設定", f"寫入 config.json 失敗：\n{e}")
