# -*- coding: utf-8 -*-
"""手動設定分頁：直接設定指定網卡的 IP、子網路遮罩、預設閘道、VLAN 與 DNS。"""
from __future__ import annotations

from typing import Callable, Optional

from PySide6.QtCore import QRegularExpression, QSize, Qt, QThread, Signal
from PySide6.QtGui import QColor, QRegularExpressionValidator
from PySide6.QtWidgets import (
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
    QStackedWidget,
    QVBoxLayout,
    QWidget,
)

from ..backend_interface import NetworkBackend
from ..theme import C, font
from ..validators import (
    COMMON_IPV6_PREFIXES,
    COMMON_PREFIXES,
    mask_label,
    mask_to_prefix,
    normalize_mask,
    parse_ipv6_prefix,
    validate_profile,
)
from ..widgets import ChevronCombo, ProtoSwitch, make_icon


class _TaskWorker(QThread):
    succeeded = Signal(object)
    failed = Signal(str)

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

    busyChanged = Signal(bool)
    applied = Signal(str, object)
    protoChanged = Signal(str)

    def __init__(self, backend: NetworkBackend, parent=None):
        super().__init__(parent)
        self.backend = backend
        self.adapters: list[dict] = []
        self._workers: list[_TaskWorker] = []
        self.busy = False
        self._user_edited = False
        self._loading = True
        self.proto_mode = "v4"
        self._build_ui()
        self._loading = False
        self._user_edited = False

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

        # ---- 方案三：左側 IPv4 / IPv6 表單堆疊 + 右側內嵌直立 v4 / v6 分段撥桿
        self.fields: dict[str, _CompactField] = {}

        def _line(ph: str = "", ip: bool = False, ip6: bool = False) -> QLineEdit:
            w = QLineEdit()
            w.setProperty("compact", "true")
            w.setPlaceholderText(ph)
            w.setMinimumWidth(0)
            w.setSizePolicy(QSizePolicy.Policy.Expanding, QSizePolicy.Policy.Fixed)
            if ip:
                w.setFont(font(12, 400, mono=True))
                w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9.]{0,15}")))
            elif ip6:
                w.setFont(font(11.5, 400, mono=True))
                w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9a-fA-F:]{0,39}")))
            w.textEdited.connect(self._mark_edited)
            return w

        self.proto_stack = QStackedWidget()

        # -- Page 0: IPv4 表單 --
        v4_w = QWidget()
        v4_l = QVBoxLayout(v4_w)
        v4_l.setContentsMargins(0, 0, 0, 0)
        v4_l.setSpacing(7)
        v4_l.addWidget(self._mode_row("IP 模式", "固定 IP (Static)", "自動取得 (DHCP)", "ip"))

        g = QGridLayout()
        g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10)
        g.setVerticalSpacing(7)
        g.setColumnStretch(0, 1)
        g.setColumnStretch(1, 1)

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
        v4_l.addLayout(g)

        div2 = QFrame()
        div2.setObjectName("Divider")
        v4_l.addWidget(div2)
        v4_l.addWidget(self._mode_row("DNS 模式", "固定 DNS", "自動取得 DNS", "dns"))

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
        v4_l.addLayout(dg)
        self.proto_stack.addWidget(v4_w)

        # -- Page 1: IPv6 表單 --
        v6_w = QWidget()
        v6_l = QVBoxLayout(v6_w)
        v6_l.setContentsMargins(0, 0, 0, 0)
        v6_l.setSpacing(7)
        v6_l.addWidget(self._tri_mode_row("IPv6", "不變更", "自動 SLAAC", "固定", "ip6"))

        g6 = QGridLayout()
        g6.setContentsMargins(0, 0, 0, 0)
        g6.setHorizontalSpacing(10)
        g6.setVerticalSpacing(7)
        g6.setColumnStretch(0, 2)
        g6.setColumnStretch(1, 1)

        self.ed_ip6 = _line("2001:db8:10::50", ip6=True)
        self.fields["ipv6_address"] = _CompactField("IPv6 位址", self.ed_ip6)
        g6.addWidget(self.fields["ipv6_address"], 0, 0, Qt.AlignmentFlag.AlignTop)

        self.cb_prefix6 = ChevronCombo()
        self.cb_prefix6.setEditable(True)
        self.cb_prefix6.setProperty("compact", "true")
        self.cb_prefix6.setFont(font(12, 400, mono=True))
        self.cb_prefix6.lineEdit().setFont(font(12, 400, mono=True))
        for pf in COMMON_IPV6_PREFIXES:
            self.cb_prefix6.addItem(f"/{pf}")
        self.cb_prefix6.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cb_prefix6.setEditText("/64")
        self.cb_prefix6.lineEdit().textEdited.connect(self._mark_edited)
        self.cb_prefix6.activated.connect(self._mark_edited)
        self.fields["ipv6_prefix"] = _CompactField("前置長度", self.cb_prefix6, "1~128")
        g6.addWidget(self.fields["ipv6_prefix"], 0, 1, Qt.AlignmentFlag.AlignTop)

        self.ed_gw6 = _line("例如 fe80::1（可留空）", ip6=True)
        self.fields["ipv6_gateway"] = _CompactField("IPv6 預設閘道", self.ed_gw6, "選填")
        g6.addWidget(self.fields["ipv6_gateway"], 1, 0, 1, 2, Qt.AlignmentFlag.AlignTop)
        v6_l.addLayout(g6)

        div6 = QFrame()
        div6.setObjectName("Divider")
        v6_l.addWidget(div6)
        v6_l.addWidget(self._tri_mode_row("DNS6", "不變更", "自動取得", "固定", "dns6"))

        dg6 = QGridLayout()
        dg6.setContentsMargins(0, 0, 0, 0)
        dg6.setHorizontalSpacing(10)
        dg6.setVerticalSpacing(6)
        dg6.setColumnStretch(0, 1)
        dg6.setColumnStretch(1, 1)
        self.ed_dns6_1 = _line("2001:4860:4860::8888", ip6=True)
        self.fields["ipv6_dns_primary"] = _CompactField("主 IPv6 DNS", self.ed_dns6_1, "選填")
        dg6.addWidget(self.fields["ipv6_dns_primary"], 0, 0, Qt.AlignmentFlag.AlignTop)
        self.ed_dns6_2 = _line("2606:4700:4700::1111", ip6=True)
        self.fields["ipv6_dns_secondary"] = _CompactField("次 IPv6 DNS", self.ed_dns6_2, "選填")
        dg6.addWidget(self.fields["ipv6_dns_secondary"], 0, 1, Qt.AlignmentFlag.AlignTop)
        v6_l.addLayout(dg6)
        self.proto_stack.addWidget(v6_w)

        self.proto_switch = ProtoSwitch("v4", card)
        self.proto_switch.protoChanged.connect(self._on_proto_switch)

        split = QHBoxLayout()
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(8)
        split.addWidget(self.proto_stack, 1)
        split.addWidget(self.proto_switch)
        cl.addLayout(split)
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

    def _tri_mode_row(self, title: str, a: str, b: str, c: str, which: str) -> QWidget:
        w = QWidget()
        h = QHBoxLayout(w)
        h.setContentsMargins(0, 0, 0, 0)
        h.setSpacing(8)
        lbl = QLabel(title)
        lbl.setProperty("role", "fieldlabel")
        lbl.setFixedWidth(44)
        lbl.setMinimumHeight(20)
        h.addWidget(lbl)
        r1, r2, r3 = QRadioButton(a), QRadioButton(b), QRadioButton(c)
        grp = QButtonGroup(w)
        for r in (r1, r2, r3):
            r.setCursor(Qt.CursorShape.PointingHandCursor)
            grp.addButton(r)
            h.addWidget(r)
            r.toggled.connect(self._on_mode_toggled)
        h.addStretch(1)
        if which == "ip6":
            self.rb_v6_keep, self.rb_v6_auto, self.rb_v6_static = r1, r2, r3
        else:
            self.rb_dns6_keep, self.rb_dns6_auto, self.rb_dns6_static = r1, r2, r3
        r1.setChecked(True)
        return w

    def _on_proto_switch(self, mode: str):
        self.set_proto_mode(mode)
        self.protoChanged.emit(self.proto_mode)

    def set_proto_mode(self, mode: str):
        target = "v6" if mode == "v6" else "v4"
        self.proto_mode = target
        self.proto_switch.set_mode(target, emit=False)
        self.proto_stack.setCurrentIndex(1 if target == "v6" else 0)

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
        self.ed_ip6.setText((status.get("ipv6_address") or "").strip())
        pf6 = int(status.get("ipv6_prefix") or 64)
        self.cb_prefix6.setEditText(f"/{pf6 if 1 <= pf6 <= 128 else 64}")
        self.ed_gw6.setText((status.get("ipv6_gateway") or "").strip())
        self.ed_dns6_1.setText((status.get("ipv6_dns_primary") or "").strip())
        self.ed_dns6_2.setText((status.get("ipv6_dns_secondary") or "").strip())
        if self.proto_mode == "v6":
            if status.get("ipv6_address") and not status.get("ipv6_dhcp_enabled", True):
                self.rb_v6_static.setChecked(True)
            else:
                self.rb_v6_auto.setChecked(True)
            if status.get("ipv6_dns_primary") and not status.get("ipv6_dns_dhcp", True):
                self.rb_dns6_static.setChecked(True)
            else:
                self.rb_dns6_auto.setChecked(True)
        else:
            self.rb_v6_keep.setChecked(True)
            self.rb_dns6_keep.setChecked(True)
        self._clear_errors()
        self._update_enabled()
        self._loading = False
        self._user_edited = False

    def build_profile(self) -> dict:
        raw_mask = self.cb_mask.currentText().strip()
        vlan_text = self.ed_vlan.text().strip()
        vlan_val: object = int(vlan_text) if vlan_text.isdigit() and int(vlan_text) <= 4094 else (vlan_text or 0)
        v6_mode = "static" if self.rb_v6_static.isChecked() else ("auto" if self.rb_v6_auto.isChecked() else "keep")
        v6_dns_mode = "static" if self.rb_dns6_static.isChecked() else ("auto" if self.rb_dns6_auto.isChecked() else "keep")
        pf6_val, _ = parse_ipv6_prefix(self.cb_prefix6.currentText())
        raw_pf6: object = pf6_val if pf6_val is not None else self.cb_prefix6.currentText().strip()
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
            "ipv6_mode": v6_mode,
            "ipv6_address": self.ed_ip6.text().strip(),
            "ipv6_prefix": raw_pf6,
            "ipv6_gateway": self.ed_gw6.text().strip(),
            "ipv6_dns_mode": v6_dns_mode,
            "ipv6_dns_primary": self.ed_dns6_1.text().strip(),
            "ipv6_dns_secondary": self.ed_dns6_2.text().strip(),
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
            if k in self.fields:
                self.fields[k].setEnabled(not dhcp)
                if dhcp:
                    self.fields[k].set_error(None)
        auto_dns = self.rb_dns_auto.isChecked()
        for k in ("dns_primary", "dns_secondary"):
            if k in self.fields:
                self.fields[k].setEnabled(not auto_dns)
                if auto_dns:
                    self.fields[k].set_error(None)
        if hasattr(self, "rb_v6_static"):
            v6_static = self.rb_v6_static.isChecked()
            for k in ("ipv6_address", "ipv6_prefix", "ipv6_gateway"):
                if k in self.fields:
                    self.fields[k].setEnabled(v6_static)
                    if not v6_static:
                        self.fields[k].set_error(None)
        if hasattr(self, "rb_dns6_static"):
            dns6_static = self.rb_dns6_static.isChecked()
            for k in ("ipv6_dns_primary", "ipv6_dns_secondary"):
                if k in self.fields:
                    self.fields[k].setEnabled(dns6_static)
                    if not dns6_static:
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
                  self.rb_static, self.rb_dhcp, self.rb_dns_static, self.rb_dns_auto,
                  self.rb_v6_keep, self.rb_v6_auto, self.rb_v6_static,
                  self.rb_dns6_keep, self.rb_dns6_auto, self.rb_dns6_static,
                  self.proto_switch):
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
            v6_err_keys = {"ipv6_address", "ipv6_prefix", "ipv6_gateway", "ipv6_dns_primary", "ipv6_dns_secondary"}
            if any(k in v6_err_keys for k in errs) and self.proto_mode != "v6":
                self.set_proto_mode("v6")
            elif not any(k in v6_err_keys for k in errs) and self.proto_mode != "v4":
                self.set_proto_mode("v4")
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
