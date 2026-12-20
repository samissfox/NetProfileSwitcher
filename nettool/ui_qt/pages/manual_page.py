# -*- coding: utf-8 -*-
"""手動設定分頁：直接設定指定網卡的 IP、子網路遮罩、預設閘道、VLAN 與 DNS。"""
from __future__ import annotations

from typing import Callable, Optional

from PyQt6.QtCore import QRegularExpression, QSize, Qt, QThread, pyqtSignal
from PyQt6.QtGui import QColor, QRegularExpressionValidator
from PyQt6.QtWidgets import (
    QButtonGroup,
    QComboBox,
    QFrame,
    QGridLayout,
    QHBoxLayout,
    QLabel,
    QLineEdit,
    QMessageBox,
    QPushButton,
    QRadioButton,
    QSizePolicy,
    QVBoxLayout,
    QWidget,
)

from ..backend_interface import NetworkBackend
from ..theme import C, font
from ..validators import (
    COMMON_PREFIXES,
    mask_label,
    mask_to_prefix,
    normalize_mask,
    validate_profile,
)
from ..widgets import ChevronCombo, make_icon


class _TaskWorker(QThread):
    succeeded = pyqtSignal(object)
    failed = pyqtSignal(str)

    def __init__(self, fn: Callable[[], object], parent=None):
        super().__init__(parent)
        self._fn = fn

    def run(self):
        try:
            self.succeeded.emit(self._fn())
        except Exception as exc:  # noqa: BLE001
            self.failed.emit(str(exc) or exc.__class__.__name__)


class _CompactField(QWidget):
    """精簡表單欄位（標籤、輸入框、錯誤提示）。"""

    def __init__(self, label: str, widget: QWidget, hint: str = "", parent=None):
        super().__init__(parent)
        lay = QVBoxLayout(self)
        lay.setContentsMargins(0, 0, 0, 0)
        lay.setSpacing(3)
        top = QHBoxLayout()
        top.setContentsMargins(0, 0, 0, 0)
        top.setSpacing(5)
        self.label = QLabel(label)
        self.label.setProperty("role", "fieldlabel")
        self.label.setMinimumHeight(16)
        top.addWidget(self.label)
        if hint:
            h = QLabel(hint)
            h.setProperty("role", "dim")
            h.setMinimumHeight(16)
            top.addWidget(h)
        top.addStretch(1)
        lay.addLayout(top)
        self.widget = widget
        lay.addWidget(widget)
        self.err = QLabel("")
        self.err.setProperty("role", "error")
        self.err.setWordWrap(True)
        self.err.hide()
        lay.addWidget(self.err)

    def set_error(self, msg: Optional[str]):
        self.widget.setProperty("error", bool(msg))
        self.widget.style().unpolish(self.widget)
        self.widget.style().polish(self.widget)
        self.err.setText(f"✕ {msg}" if msg else "")
        self.err.setVisible(bool(msg))

    def setEnabled(self, on: bool):
        super().setEnabled(on)
        self.label.setStyleSheet("" if on else f"color:{C['dim']};")


class ManualPage(QWidget):
    """切換分頁旁邊的「手動設定」頁，可直接套用 IP / DNS / VLAN 至網卡。"""

    busyChanged = pyqtSignal(bool)
    applied = pyqtSignal(str, object)

    def __init__(self, backend: NetworkBackend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.adapters: list[dict] = []
        self._workers: list[_TaskWorker] = []
        self.busy = False
        self._user_edited = False
        self._loading = False
        self._build_ui()

    def _build_ui(self):
        root = QVBoxLayout(self)
        root.setContentsMargins(0, 0, 0, 0)
        root.setSpacing(8)

        card = QFrame()
        card.setObjectName("Card")
        card.setSizePolicy(QSizePolicy.Policy.Preferred, QSizePolicy.Policy.Minimum)
        cl = QVBoxLayout(card)
        cl.setContentsMargins(12, 10, 12, 12)
        cl.setSpacing(8)

        # ---- 目標網卡 + 讀取現況
        nic_head = QHBoxLayout()
        nic_head.setContentsMargins(0, 0, 0, 0)
        nic_head.setSpacing(6)
        lbl_nic = QLabel("目標網卡")
        lbl_nic.setProperty("role", "fieldlabel")
        lbl_nic.setMinimumHeight(18)
        nic_head.addWidget(lbl_nic)
        nic_head.addStretch(1)
        self.btn_read = QPushButton(" 讀取現況")
        self.btn_read.setIcon(make_icon("refresh", C["text2"], 13))
        self.btn_read.setIconSize(QSize(12, 12))
        self.btn_read.setProperty("kind", "ghost")
        self.btn_read.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_read.setToolTip("讀取所選網卡目前的實際 IP、遮罩、閘道、DNS 與 VLAN")
        self.btn_read.clicked.connect(self.read_current)
        nic_head.addWidget(self.btn_read)
        cl.addLayout(nic_head)

        self.cb_adapter = ChevronCombo()
        self.cb_adapter.setProperty("compact", "true")
        self.cb_adapter.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_adapter.setMinimumContentsLength(12)
        self.cb_adapter.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cb_adapter.view().setMinimumWidth(380)
        self.cb_adapter.currentIndexChanged.connect(self._on_adapter_changed)
        cl.addWidget(self.cb_adapter)

        div1 = QFrame()
        div1.setObjectName("Divider")
        cl.addWidget(div1)

        # ---- IP 模式
        cl.addWidget(self._mode_row("IP 模式", "固定 IP (Static)", "自動取得 (DHCP)", "ip"))

        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(7)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)

        self.fields: dict[str, _CompactField] = {}

        def _line(ph: str = "", ip: bool = False) -> QLineEdit:
            w = QLineEdit()
            w.setProperty("compact", "true")
            w.setPlaceholderText(ph)
            w.setMinimumWidth(0)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if ip:
                w.setFont(font(12, 400, mono=True))
                w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9.]{0,15}")))
            w.textEdited.connect(self._mark_edited)
            return w

        self.ed_ip = _line("192.168.1.100", ip=True)
        self.fields["ip_address"] = _CompactField("IPv4 位址", self.ed_ip)
        g.addWidget(self.fields["ip_address"], 0, 0, Qt.AlignmentFlag.AlignTop)

        self.cb_mask = ChevronCombo()
        self.cb_mask.setEditable(True)
        self.cb_mask.setProperty("compact", "true")
        self.cb_mask.setSizeAdjustPolicy(QComboBox.SizeAdjustPolicy.AdjustToMinimumContentsLengthWithIcon)
        self.cb_mask.setMinimumContentsLength(10)
        self.cb_mask.setMinimumWidth(0)
        self.cb_mask.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
        self.cb_mask.setFont(font(12, 400, mono=True))
        self.cb_mask.lineEdit().setFont(font(12, 400, mono=True))
        for pf in COMMON_PREFIXES:
            self.cb_mask.addItem(mask_label(pf))
        self.cb_mask.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cb_mask.lineEdit().setPlaceholderText("255.255.255.0 或 /24")
        self.cb_mask.setEditText(mask_label(24))
        self.cb_mask.lineEdit().textEdited.connect(self._mark_edited)
        self.cb_mask.activated.connect(self._mark_edited)
        self.fields["subnet_mask"] = _CompactField("子網路遮罩", self.cb_mask)
        g.addWidget(self.fields["subnet_mask"], 0, 1, Qt.AlignmentFlag.AlignTop)

        self.ed_gw = _line("可留空", ip=True)
        self.fields["gateway"] = _CompactField("預設閘道", self.ed_gw, "選填")
        g.addWidget(self.fields["gateway"], 1, 0, Qt.AlignmentFlag.AlignTop)

        self.ed_vlan = _line("0 = 不使用")
        self.ed_vlan.setFont(font(12, 400, mono=True))
        self.ed_vlan.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,4}")))
        self.fields["vlan_id"] = _CompactField("VLAN ID", self.ed_vlan, "0~4094")
        g.addWidget(self.fields["vlan_id"], 1, 1, Qt.AlignmentFlag.AlignTop)

        cl.addLayout(g)

        div2 = QFrame()
        div2.setObjectName("Divider")
        cl.addWidget(div2)

        # ---- DNS 模式
        cl.addWidget(self._mode_row("DNS 模式", "固定 DNS", "自動取得 DNS", "dns"))

        dg = QGridLayout()
        dg.setContentsMargins(0, 0, 0, 0)
        dg.setHorizontalSpacing(10)
        dg.setVerticalSpacing(6)
        dg.setColumnStretch(0, 1)
        dg.setColumnStretch(1, 1)

        self.ed_dns1 = _line("8.8.8.8", ip=True)
        self.fields["dns_primary"] = _CompactField("主 DNS", self.ed_dns1, "選填")
        dg.addWidget(self.fields["dns_primary"], 0, 0, Qt.AlignmentFlag.AlignTop)

        self.ed_dns2 = _line("1.1.1.1", ip=True)
        self.fields["dns_secondary"] = _CompactField("次 DNS", self.ed_dns2, "選填")
        dg.addWidget(self.fields["dns_secondary"], 0, 1, Qt.AlignmentFlag.AlignTop)

        cl.addLayout(dg)
        root.addWidget(card)

        # ---- 訊息與操作列
        self.lbl_feedback = QLabel("")
        self.lbl_feedback.setWordWrap(True)
        self.lbl_feedback.setMinimumHeight(18)
        self.lbl_feedback.hide()
        root.addWidget(self.lbl_feedback)

        actions = QHBoxLayout()
        actions.setContentsMargins(0, 0, 0, 0)
        actions.setSpacing(8)
        self.btn_dhcp = QPushButton("恢復 DHCP")
        self.btn_dhcp.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_dhcp.setToolTip("將目前選擇的網卡清除固定 IP、DNS 與 VLAN，切回 DHCP")
        self.btn_dhcp.clicked.connect(self.restore_dhcp_now)
        actions.addWidget(self.btn_dhcp)
        actions.addStretch(1)
        self.btn_apply = QPushButton("套用至網卡")
        self.btn_apply.setProperty("kind", "primary")
        self.btn_apply.setCursor(Qt.CursorShape.PointingHandCursor)
        self.btn_apply.setToolTip("立即將上方設定寫入所選網卡")
        self.btn_apply.clicked.connect(self.apply_now)
        actions.addWidget(self.btn_apply)
        root.addLayout(actions)
        root.addStretch(1)

        self._update_enabled()

    def _mode_row(self, title: str, a: str, b: str, which: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(14)
        lbl = QLabel(title)
        lbl.setProperty("role", "fieldlabel")
        lbl.setFixedWidth(56)
        lbl.setMinimumHeight(20)
        h.addWidget(lbl)
        r1, r2 = QRadioButton(a), QRadioButton(b)
        for r in (r1, r2):
            r.setCursor(Qt.CursorShape.PointingHandCursor)
        grp = QButtonGroup(w)
        grp.addButton(r1)
        grp.addButton(r2)
        h.addWidget(r1)
        h.addWidget(r2)
        h.addStretch(1)
        if which == "ip":
            self.rb_static, self.rb_dhcp = r1, r2
            r2.toggled.connect(self._on_mode_toggled)
        else:
            self.rb_dns_static, self.rb_dns_auto = r1, r2
            r2.toggled.connect(self._on_mode_toggled)
        r1.setChecked(True)
        return w

    # ------------------------------------------------------------------ 同步與表單資料
    def selected_adapter(self) -> str:
        return (self.cb_adapter.currentData() or "").strip()

    def sync_adapters(self, adapters: list[dict], status: Optional[dict] = None):
        """由主視窗呼叫：更新網卡清單，並在尚未手動編輯時帶入目前網卡狀態。"""
        self.adapters = list(adapters or [])
        prev = self.selected_adapter()
        preferred = prev or ((status or {}).get("adapter_name") or "").strip()

        self._loading = True
        cb = self.cb_adapter
        cb.blockSignals(True)
        cb.clear()
        names = [a["name"] for a in self.adapters]
        if preferred and preferred not in names:
            cb.addItem(f"{preferred}（不在系統中）", preferred)
            cb.setItemData(0, QColor(C["warning"]), Qt.ItemDataRole.ForegroundRole)
        for a in self.adapters:
            state = "已連線" if a.get("connected") else "未連線"
            text = f"{a['name']} — {a.get('description', '')}（{state}）"
            cb.addItem(text, a["name"])
            cb.setItemData(cb.count() - 1, text, Qt.ItemDataRole.ToolTipRole)
        idx = cb.findData(preferred)
        cb.setCurrentIndex(idx if idx >= 0 else 0)
        cb.setToolTip(cb.currentText())
        cb.blockSignals(False)
        self._loading = False

        if status and not self._user_edited:
            st_name = (status.get("adapter_name") or "").strip()
            if not st_name or st_name.casefold() == self.selected_adapter().casefold():
                self.load_from_status(status)

    def load_from_status(self, status: dict):
        """把網卡實際狀態填入表單。"""
        if not status:
            return
        self._loading = True
        (self.rb_dhcp if status.get("dhcp_enabled") else self.rb_static).setChecked(True)
        self.ed_ip.setText((status.get("ip_address") or "").strip())
        mask = (status.get("subnet_mask") or "").strip()
        pf = mask_to_prefix(mask)
        if pf is not None:
            self.cb_mask.setEditText(mask_label(pf))
        elif mask:
            self.cb_mask.setEditText(mask)
        else:
            self.cb_mask.setEditText(mask_label(24))
        self.ed_gw.setText((status.get("gateway") or "").strip())
        vlan = status.get("vlan_id")
        self.ed_vlan.setText("" if vlan in (None, 0, "0", "") else str(vlan))
        (self.rb_dns_auto if status.get("dns_dhcp") else self.rb_dns_static).setChecked(True)
        self.ed_dns1.setText((status.get("dns_primary") or "").strip())
        self.ed_dns2.setText((status.get("dns_secondary") or "").strip())
        self._clear_errors()
        self._update_enabled()
        self._loading = False
        self._user_edited = False

    def build_profile(self) -> dict:
        raw_mask = self.cb_mask.currentText().strip()
        vlan_text = self.ed_vlan.text().strip()
        vlan_val: object = int(vlan_text) if vlan_text.isdigit() and int(vlan_text) <= 4094 else (vlan_text or 0)
        return {
            "id": 0,
            "name": "手動設定",
            "adapter_name": self.selected_adapter(),
            "dhcp_enabled": self.rb_dhcp.isChecked(),
            "ip_address": self.ed_ip.text().strip(),
            "subnet_mask": normalize_mask(raw_mask) or raw_mask,
            "gateway": self.ed_gw.text().strip(),
            "dns_dhcp": self.rb_dns_auto.isChecked(),
            "dns_primary": self.ed_dns1.text().strip(),
            "dns_secondary": self.ed_dns2.text().strip(),
            "vlan_id": vlan_val,
        }

    # ------------------------------------------------------------------ 互動與驗證
    def _mark_edited(self, *_):
        if not self._loading:
            self._user_edited = True

    def _on_adapter_changed(self, _idx: int):
        self.cb_adapter.setToolTip(self.cb_adapter.currentText())
        if not self._loading:
            self._clear_errors()

    def _on_mode_toggled(self, _checked: bool):
        self._update_enabled()
        self._mark_edited()

    def _update_enabled(self):
        dhcp = self.rb_dhcp.isChecked()
        for k in ("ip_address", "subnet_mask", "gateway"):
            self.fields[k].setEnabled(not dhcp)
            if dhcp:
                self.fields[k].set_error(None)
        auto_dns = self.rb_dns_auto.isChecked()
        for k in ("dns_primary", "dns_secondary"):
            self.fields[k].setEnabled(not auto_dns)
            if auto_dns:
                self.fields[k].set_error(None)

    def _clear_errors(self):
        for f in self.fields.values():
            f.set_error(None)

    def _set_feedback(self, text: str, kind: str = "info"):
        if not text:
            self.lbl_feedback.hide()
            return
        color = {
            "ok": C["success"],
            "warn": C["warning"],
            "error": C["danger"],
            "info": C["primary_h"],
        }.get(kind, C["text2"])
        self.lbl_feedback.setStyleSheet(f"color:{color};font-size:11.5px;")
        self.lbl_feedback.setText(text)
        self.lbl_feedback.show()

    def _set_busy(self, on: bool, label: str = ""):
        self.busy = on
        for w in (self.cb_adapter, self.btn_read, self.btn_apply, self.btn_dhcp,
                  self.rb_static, self.rb_dhcp, self.rb_dns_static, self.rb_dns_auto):
            w.setEnabled(not on)
        if on:
            for f in self.fields.values():
                f.setEnabled(False)
            self.btn_apply.setText(label or "套用中…")
        else:
            self.btn_apply.setText("套用至網卡")
            self._update_enabled()
        self.busyChanged.emit(on)

    def _run_bg(self, fn: Callable[[], object], ok, fail):
        w = _TaskWorker(fn, self)
        w.succeeded.connect(ok)
        w.failed.connect(fail)
        w.finished.connect(lambda: self._workers.remove(w) if w in self._workers else None)
        self._workers.append(w)
        w.start()

    # ------------------------------------------------------------------ 動作
    def read_current(self):
        if self.busy:
            return
        adapter = self.selected_adapter()
        if not adapter:
            self._set_feedback("請先選擇目標網卡。", "error")
            return
        self._set_busy(True, "讀取中…")
        self._set_feedback(f"正在讀取「{adapter}」目前設定…", "info")

        def _ok(st):
            self._set_busy(False)
            self.load_from_status(st or {})
            self._set_feedback(f"已帶入「{adapter}」目前網卡設定。", "ok")

        def _fail(msg):
            self._set_busy(False)
            self._set_feedback(f"讀取失敗：{msg}", "error")

        self._run_bg(lambda: self.backend.get_status(adapter), _ok, _fail)

    def apply_now(self):
        if self.busy:
            return
        profile = self.build_profile()
        errs = validate_profile(profile)
        self._clear_errors()
        if errs:
            for key, msg in errs.items():
                if key in self.fields:
                    self.fields[key].set_error(msg)
            first_msg = next(iter(errs.values()))
            self._set_feedback(f"請修正欄位：{first_msg}", "error")
            return

        adapter = profile["adapter_name"]
        profile["vlan_id"] = int(profile.get("vlan_id") or 0)
        self._set_busy(True, "套用中…")
        self._set_feedback(f"正在套用手動設定至「{adapter}」…", "info")

        def _ok(res):
            self._set_busy(False)
            self._user_edited = False
            warns = (res or {}).get("warnings") or []
            if warns:
                self._set_feedback("已套用（含警告），詳見提示視窗。", "warn")
                box = QMessageBox(
                    QMessageBox.Icon.Warning,
                    "手動設定已套用（含警告）",
                    "\n\n".join(warns),
                    QMessageBox.StandardButton.Ok,
                    self,
                )
                box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
                box.exec()
            else:
                self._set_feedback(f"已成功套用手動設定至「{adapter}」。", "ok")
            if isinstance((res or {}).get("status"), dict):
                self.load_from_status(res["status"])
            self.applied.emit(adapter, res)

        def _fail(msg):
            self._set_busy(False)
            self._set_feedback(f"套用失敗：{msg}", "error")
            box = QMessageBox(
                QMessageBox.Icon.Critical,
                "手動設定套用失敗",
                f"無法套用至「{adapter}」。\n\n{msg}",
                QMessageBox.StandardButton.Ok,
                self,
            )
            box.setWindowFlag(Qt.WindowType.WindowStaysOnTopHint, True)
            box.exec()

        self._run_bg(lambda: self.backend.apply_profile(profile), _ok, _fail)

    def restore_dhcp_now(self):
        if self.busy:
            return
        adapter = self.selected_adapter()
        if not adapter:
            self._set_feedback("請先選擇目標網卡。", "error")
            return
        self._set_busy(True, "恢復中…")
        self._set_feedback(f"正在將「{adapter}」恢復為 DHCP…", "info")

        def _ok(res):
            self._set_busy(False)
            self._user_edited = False
            warns = (res or {}).get("warnings") or []
            if warns:
                self._set_feedback("已恢復 DHCP（含警告）。", "warn")
            else:
                self._set_feedback(f"已將「{adapter}」恢復為 DHCP。", "ok")
            if isinstance((res or {}).get("status"), dict):
                self.load_from_status(res["status"])
            self.applied.emit(adapter, res)

        def _fail(msg):
            self._set_busy(False)
            self._set_feedback(f"恢復 DHCP 失敗：{msg}", "error")

        self._run_bg(lambda: self.backend.restore_dhcp(adapter), _ok, _fail)
