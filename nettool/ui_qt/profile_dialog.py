# -*- coding: utf-8 -*-
"""組別設定編輯視窗：頁籤 1~6、雙欄精簡表單、即時驗證。"""
from __future__ import annotations

import copy
from typing import Optional

from PySide6.QtCore import QPoint, QRectF, QRegularExpression, QSize, Qt
from PySide6.QtGui import QColor, QGuiApplication, QKeySequence, QPainter, QRegularExpressionValidator, QShortcut
from PySide6.QtWidgets import (QButtonGroup, QComboBox, QDialog, QFrame, QGridLayout, QHBoxLayout,
                             QLabel, QLineEdit, QPushButton, QRadioButton, QStackedWidget, QVBoxLayout, QWidget)

from .theme import C, DIALOG_W, font
from .validators import (COMMON_IPV6_PREFIXES, COMMON_PREFIXES, mask_label, mask_to_prefix,
                         normalize_mask, parse_ipv6_prefix, validate_profile)
from .widgets import ChevronCombo, ProtoSwitch, SegmentedTabs, TitleBar, TitleButton, paint_icon




class Field(QWidget):
    """標籤在上、欄位、錯誤訊息在下。"""
    def __init__(self, label: str, widget: QWidget, hint: str = "", parent=None):
        super().__init__(parent)
        v = QVBoxLayout(self)
        v.setContentsMargins(0, 0, 0, 0)
        v.setSpacing(3)
        top = QHBoxLayout(); top.setSpacing(6)
        self.label = QLabel(label); self.label.setProperty("role", "fieldlabel")
        top.addWidget(self.label)
        if hint:
            h = QLabel(hint); h.setProperty("role", "dim"); top.addWidget(h)
        top.addStretch(1)
        v.addLayout(top)
        self.widget = widget
        v.addWidget(widget)
        self.err = QLabel(); self.err.setProperty("role", "error")
        self.err.setWordWrap(True)
        self.err.hide()
        v.addWidget(self.err)

    def set_error(self, msg: Optional[str]):
        self.widget.setProperty("error", bool(msg))
        self.widget.style().unpolish(self.widget); self.widget.style().polish(self.widget)
        self.err.setText(f"✕  {msg}" if msg else "")
        self.err.setVisible(bool(msg))

    def setEnabled(self, on):
        super().setEnabled(on)
        self.label.setStyleSheet("" if on else f"color:{C['dim']};")


class DialogPanel(QFrame):
    def paintEvent(self, _):
        p = QPainter(self)
        p.setRenderHint(QPainter.RenderHint.Antialiasing)
        p.setPen(QColor("#2C3850")); p.setBrush(QColor(C["bg"]))
        p.drawRoundedRect(QRectF(self.rect()).adjusted(0.5, 0.5, -0.5, -0.5), 10, 10)


class ProfileDialog(QDialog):
    def __init__(self, profiles: list[dict], adapters: list[dict], start_index: int = 0,
                 parent=None, initial_proto: str = "v4"):
        super().__init__(parent, Qt.WindowType.Dialog | Qt.WindowType.FramelessWindowHint)
        self.setAttribute(Qt.WidgetAttribute.WA_TranslucentBackground, True)
        self.setWindowTitle("編輯組別設定")
        self.setModal(True)
        self.original = copy.deepcopy(profiles[:6])
        self.work = copy.deepcopy(profiles[:6])
        self.adapters = adapters or []
        self.idx = start_index
        self.proto_mode = "v6" if initial_proto == "v6" else "v4"
        self.result_profiles: Optional[list[dict]] = None
        self.apply_id: Optional[int] = None
        self._loading = True
        self._touched: set[str] = set()
        self._build()
        self._load(self.idx)
        self.tabs.set_current(self.idx)
        self.set_proto_mode(self.proto_mode)
        self._refresh_tab_marks()

    # ------------------------------------------------------------------ 建構
    def _build(self):
        outer = QVBoxLayout(self); outer.setContentsMargins(0, 0, 0, 0)
        panel = DialogPanel(); outer.addWidget(panel)
        root = QVBoxLayout(panel); root.setContentsMargins(1, 1, 1, 1); root.setSpacing(0)
        tb = TitleBar("編輯組別設定", self)
        close = TitleButton("close", "取消（Esc）", close=True); close.clicked.connect(self.reject)
        tb.add_button(close)
        root.addWidget(tb)

        body = QVBoxLayout(); body.setContentsMargins(14, 0, 14, 12); body.setSpacing(8)
        root.addLayout(body)
        sub = QLabel("可切換 6 組；儲存前會檢查 IP、遮罩、DNS 與 VLAN。")
        sub.setProperty("role", "muted")
        body.addWidget(sub)
        self.tabs = SegmentedTabs([f"組別 {i}" for i in range(1, 7)])
        self.tabs.currentChanged.connect(self._on_tab)
        body.addWidget(self.tabs)

        card = QFrame(); card.setObjectName("Card")
        card_l = QVBoxLayout(card); card_l.setContentsMargins(12, 10, 12, 12); card_l.setSpacing(8)
        self.fields: dict[str, Field] = {}

        def line(ph="", ip=False, ip6=False):
            w = QLineEdit(); w.setPlaceholderText(ph)
            if ip:
                w.setFont(font(12.5, 400, mono=True))
                w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9.]{0,15}")))
            elif ip6:
                w.setFont(font(11.5, 400, mono=True))
                w.setValidator(QRegularExpressionValidator(QRegularExpression(r"[0-9a-fA-F:]{0,39}")))
            return w

        self.ed_name = line("例如：組別 1 - 公司內網")
        self.fields["name"] = Field("組別名稱", self.ed_name)
        card_l.addWidget(self.fields["name"])

        self.cb_adapter = ChevronCombo()
        self.cb_adapter.view().setMinimumWidth(380)
        self.fields["adapter_name"] = Field("目標網卡", self.cb_adapter)
        card_l.addWidget(self.fields["adapter_name"])

        top_sep = QFrame(); top_sep.setObjectName("Divider")
        card_l.addWidget(top_sep)

        # ---- 方案三：左側 IPv4 / IPv6 堆疊 + 右側內嵌直立 v4/v6 分段撥桿
        self.proto_stack = QStackedWidget()

        # Page 0: IPv4
        v4_pane = QWidget()
        g = QGridLayout(v4_pane); g.setContentsMargins(0, 0, 0, 0)
        g.setHorizontalSpacing(10); g.setVerticalSpacing(8)
        g.setColumnStretch(0, 1); g.setColumnStretch(1, 1)

        g.addWidget(self._mode_row("IP 模式", "固定 IP (Static)", "自動取得 (DHCP)", "ip"), 0, 0, 1, 2)
        self.ed_ip = line("192.168.1.100", ip=True)
        self.fields["ip_address"] = Field("IPv4 位址", self.ed_ip)
        g.addWidget(self.fields["ip_address"], 1, 0, Qt.AlignmentFlag.AlignTop)
        self.cb_mask = ChevronCombo(); self.cb_mask.setEditable(True)
        self.cb_mask.setFont(font(12.5, 400, mono=True))
        self.cb_mask.lineEdit().setFont(font(12.5, 400, mono=True))
        for pf in COMMON_PREFIXES:
            self.cb_mask.addItem(mask_label(pf))
        self.cb_mask.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cb_mask.lineEdit().setPlaceholderText("255.255.255.0 或 /24")
        self.fields["subnet_mask"] = Field("子網路遮罩", self.cb_mask)
        g.addWidget(self.fields["subnet_mask"], 1, 1, Qt.AlignmentFlag.AlignTop)
        self.ed_gw = line("可留空", ip=True)
        self.fields["gateway"] = Field("預設閘道", self.ed_gw, "選填")
        g.addWidget(self.fields["gateway"], 2, 0, Qt.AlignmentFlag.AlignTop)
        self.ed_vlan = line("0 = 不使用")
        self.ed_vlan.setFont(font(12.5, 400, mono=True))
        self.ed_vlan.setValidator(QRegularExpressionValidator(QRegularExpression(r"\d{0,4}")))
        self.fields["vlan_id"] = Field("VLAN ID", self.ed_vlan, "0 ~ 4094")
        g.addWidget(self.fields["vlan_id"], 2, 1, Qt.AlignmentFlag.AlignTop)

        sep = QFrame(); sep.setObjectName("Divider")
        g.addWidget(sep, 3, 0, 1, 2)
        g.addWidget(self._mode_row("DNS 模式", "固定 DNS", "自動取得 DNS", "dns"), 4, 0, 1, 2)
        self.ed_dns1 = line("8.8.8.8", ip=True)
        self.fields["dns_primary"] = Field("主 DNS", self.ed_dns1, "選填")
        g.addWidget(self.fields["dns_primary"], 5, 0, Qt.AlignmentFlag.AlignTop)
        self.ed_dns2 = line("1.1.1.1", ip=True)
        self.fields["dns_secondary"] = Field("次 DNS", self.ed_dns2, "選填")
        g.addWidget(self.fields["dns_secondary"], 5, 1, Qt.AlignmentFlag.AlignTop)
        self.proto_stack.addWidget(v4_pane)

        # Page 1: IPv6
        v6_pane = QWidget()
        g6 = QGridLayout(v6_pane); g6.setContentsMargins(0, 0, 0, 0)
        g6.setHorizontalSpacing(10); g6.setVerticalSpacing(8)
        g6.setColumnStretch(0, 2); g6.setColumnStretch(1, 1)

        g6.addWidget(self._tri_mode_row("IPv6", "不變更", "自動 SLAAC", "固定", "ip6"), 0, 0, 1, 2)
        self.ed_ip6 = line("2001:db8:10::50", ip6=True)
        self.fields["ipv6_address"] = Field("IPv6 位址", self.ed_ip6)
        g6.addWidget(self.fields["ipv6_address"], 1, 0, Qt.AlignmentFlag.AlignTop)
        self.cb_prefix6 = ChevronCombo(); self.cb_prefix6.setEditable(True)
        self.cb_prefix6.setFont(font(12, 400, mono=True))
        self.cb_prefix6.lineEdit().setFont(font(12, 400, mono=True))
        for pf in COMMON_IPV6_PREFIXES:
            self.cb_prefix6.addItem(f"/{pf}")
        self.cb_prefix6.setInsertPolicy(QComboBox.InsertPolicy.NoInsert)
        self.cb_prefix6.setEditText("/64")
        self.fields["ipv6_prefix"] = Field("前置長度", self.cb_prefix6, "1~128")
        g6.addWidget(self.fields["ipv6_prefix"], 1, 1, Qt.AlignmentFlag.AlignTop)
        self.ed_gw6 = line("例如 fe80::1（可留空）", ip6=True)
        self.fields["ipv6_gateway"] = Field("IPv6 預設閘道", self.ed_gw6, "選填")
        g6.addWidget(self.fields["ipv6_gateway"], 2, 0, 1, 2, Qt.AlignmentFlag.AlignTop)

        sep6 = QFrame(); sep6.setObjectName("Divider")
        g6.addWidget(sep6, 3, 0, 1, 2)
        g6.addWidget(self._tri_mode_row("DNS6", "不變更", "自動取得", "固定", "dns6"), 4, 0, 1, 2)
        self.ed_dns6_1 = line("2001:4860:4860::8888", ip6=True)
        self.fields["ipv6_dns_primary"] = Field("主 IPv6 DNS", self.ed_dns6_1, "選填")
        g6.addWidget(self.fields["ipv6_dns_primary"], 5, 0, Qt.AlignmentFlag.AlignTop)
        self.ed_dns6_2 = line("2606:4700:4700::1111", ip6=True)
        self.fields["ipv6_dns_secondary"] = Field("次 IPv6 DNS", self.ed_dns6_2, "選填")
        g6.addWidget(self.fields["ipv6_dns_secondary"], 5, 1, Qt.AlignmentFlag.AlignTop)
        self.proto_stack.addWidget(v6_pane)

        self.proto_switch = ProtoSwitch(self.proto_mode, card)
        self.proto_switch.protoChanged.connect(self.set_proto_mode)

        split = QHBoxLayout(); split.setContentsMargins(0, 0, 0, 0); split.setSpacing(8)
        split.addWidget(self.proto_stack, 1)
        split.addWidget(self.proto_switch)
        card_l.addLayout(split)
        body.addWidget(card)

        # 頁尾
        foot = QHBoxLayout(); foot.setSpacing(8)
        self.lbl_msg = QLabel(""); self.lbl_msg.setProperty("role", "error")
        self.lbl_msg.setWordWrap(True)
        foot.addWidget(self.lbl_msg, 1)
        self.btn_cancel = QPushButton("取消"); self.btn_cancel.clicked.connect(self.reject)
        self.btn_save = QPushButton("儲存設定"); self.btn_save.setProperty("kind", "primary")
        self.btn_save.setToolTip("儲存 6 組設定（Ctrl+S）")
        self.btn_save.clicked.connect(lambda: self._commit(apply=False))
        self.btn_apply = QPushButton("套用並立即切換"); self.btn_apply.setProperty("kind", "success")
        self.btn_apply.setToolTip("儲存後立即切換到目前編輯的組別")
        self.btn_apply.clicked.connect(lambda: self._commit(apply=True))
        for b in (self.btn_cancel, self.btn_save, self.btn_apply):
            b.setFixedHeight(30); b.setCursor(Qt.CursorShape.PointingHandCursor)
            b.setAutoDefault(False)
            foot.addWidget(b)
        body.addSpacing(2)
        body.addLayout(foot)
        sc_save = QShortcut(QKeySequence("Ctrl+S"), self)
        sc_save.activated.connect(lambda: self._commit(False))

        # 即時驗證：欄位被碰過（離開焦點）後才開始即時標紅，避免一打字就報錯
        for key, f in self.fields.items():
            w = f.widget
            le = w.lineEdit() if isinstance(w, QComboBox) and w.isEditable() else w
            if isinstance(le, QLineEdit):
                le.textChanged.connect(lambda _t, k=key: self._live(k))
                le.editingFinished.connect(lambda k=key: self._touch(k))
        self.cb_adapter.currentIndexChanged.connect(lambda _i: self._live("adapter_name"))

        self.setFixedWidth(DIALOG_W)

    def _mode_row(self, title, a, b, which):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(14)
        l = QLabel(title); l.setProperty("role", "fieldlabel"); l.setFixedWidth(56)
        h.addWidget(l)
        r1, r2 = QRadioButton(a), QRadioButton(b)
        for r in (r1, r2):
            r.setCursor(Qt.CursorShape.PointingHandCursor)
        grp = QButtonGroup(w); grp.addButton(r1); grp.addButton(r2)
        h.addWidget(r1); h.addWidget(r2); h.addStretch(1)
        if which == "ip":
            self.rb_static, self.rb_dhcp = r1, r2
            r2.toggled.connect(self._update_enabled)
        else:
            self.rb_dns_static, self.rb_dns_auto = r1, r2
            r2.toggled.connect(self._update_enabled)
        r1.setChecked(True)
        return w

    def _tri_mode_row(self, title, a, b, c, which):
        w = QWidget(); h = QHBoxLayout(w); h.setContentsMargins(0, 0, 0, 0); h.setSpacing(8)
        l = QLabel(title); l.setProperty("role", "fieldlabel"); l.setFixedWidth(44)
        h.addWidget(l)
        r1, r2, r3 = QRadioButton(a), QRadioButton(b), QRadioButton(c)
        grp = QButtonGroup(w)
        for r in (r1, r2, r3):
            r.setCursor(Qt.CursorShape.PointingHandCursor)
            grp.addButton(r); h.addWidget(r)
            r.toggled.connect(self._update_enabled)
        h.addStretch(1)
        if which == "ip6":
            self.rb_v6_keep, self.rb_v6_auto, self.rb_v6_static = r1, r2, r3
        else:
            self.rb_dns6_keep, self.rb_dns6_auto, self.rb_dns6_static = r1, r2, r3
        r1.setChecked(True)
        return w

    def set_proto_mode(self, mode: str):
        target = "v6" if mode == "v6" else "v4"
        self.proto_mode = target
        self.proto_switch.set_mode(target, emit=False)
        self.proto_stack.setCurrentIndex(1 if target == "v6" else 0)

    # ------------------------------------------------------------------ 資料 ↔ 表單
    def _fill_adapters(self, current: str):
        cb = self.cb_adapter
        cb.blockSignals(True)
        cb.clear()
        names = [a["name"] for a in self.adapters]
        if current and current not in names:
            cb.addItem(f"{current}（不在系統中）", current)
            cb.setItemData(0, QColor(C["warning"]), Qt.ItemDataRole.ForegroundRole)
        for a in self.adapters:
            state = "已連線" if a.get("connected") else "未連線"
            text = f"{a['name']} — {a.get('description', '')}（{state}）"
            cb.addItem(text, a["name"])
            cb.setItemData(cb.count() - 1, text, Qt.ItemDataRole.ToolTipRole)
        i = cb.findData(current)
        cb.setCurrentIndex(i if i >= 0 else 0)
        cb.setToolTip(cb.currentText())
        cb.blockSignals(False)

    def _load(self, i):
        self._loading = True
        p = self.work[i]
        self.ed_name.setText(p.get("name", ""))
        self._fill_adapters(p.get("adapter_name", ""))
        (self.rb_dhcp if p.get("dhcp_enabled") else self.rb_static).setChecked(True)
        self.ed_ip.setText(p.get("ip_address", ""))
        m = p.get("subnet_mask", "") or ""
        pf = mask_to_prefix(m)
        self.cb_mask.setEditText(mask_label(pf) if pf is not None else m)
        if not m and not p.get("dhcp_enabled"):
            self.cb_mask.setEditText(mask_label(24))
        self.ed_gw.setText(p.get("gateway", ""))
        vlan = p.get("vlan_id", 0)
        self.ed_vlan.setText("" if vlan in (0, "0", None, "") else str(vlan))
        (self.rb_dns_auto if p.get("dns_dhcp") else self.rb_dns_static).setChecked(True)
        self.ed_dns1.setText(p.get("dns_primary", ""))
        self.ed_dns2.setText(p.get("dns_secondary", ""))
        v6_m = (p.get("ipv6_mode") or "keep").strip().lower()
        (self.rb_v6_static if v6_m == "static" else (self.rb_v6_auto if v6_m == "auto" else self.rb_v6_keep)).setChecked(True)
        self.ed_ip6.setText(p.get("ipv6_address", ""))
        pf6 = int(p.get("ipv6_prefix") or 64)
        self.cb_prefix6.setEditText(f"/{pf6 if 1 <= pf6 <= 128 else 64}")
        self.ed_gw6.setText(p.get("ipv6_gateway", ""))
        d6_m = (p.get("ipv6_dns_mode") or "keep").strip().lower()
        (self.rb_dns6_static if d6_m == "static" else (self.rb_dns6_auto if d6_m == "auto" else self.rb_dns6_keep)).setChecked(True)
        self.ed_dns6_1.setText(p.get("ipv6_dns_primary", ""))
        self.ed_dns6_2.setText(p.get("ipv6_dns_secondary", ""))
        self._touched.clear()
        for f in self.fields.values():
            f.set_error(None)
        self._update_enabled()
        self._loading = False
        self._show_errors(self._errors_for_tab(i), only_touched=False) if self.tabs.btns[i].error else None

    def _read(self) -> dict:
        p = copy.deepcopy(self.work[self.idx])
        p["name"] = self.ed_name.text().strip()
        p["adapter_name"] = self.cb_adapter.currentData() or ""
        p["dhcp_enabled"] = self.rb_dhcp.isChecked()
        p["ip_address"] = self.ed_ip.text().strip()
        raw_mask = self.cb_mask.currentText().strip()
        p["subnet_mask"] = normalize_mask(raw_mask) or raw_mask
        p["gateway"] = self.ed_gw.text().strip()
        p["dns_dhcp"] = self.rb_dns_auto.isChecked()
        p["dns_primary"] = self.ed_dns1.text().strip()
        p["dns_secondary"] = self.ed_dns2.text().strip()
        t = self.ed_vlan.text().strip()
        p["vlan_id"] = int(t) if t.isdigit() and int(t) <= 4094 else (t or 0)
        p["ipv6_mode"] = "static" if self.rb_v6_static.isChecked() else ("auto" if self.rb_v6_auto.isChecked() else "keep")
        p["ipv6_address"] = self.ed_ip6.text().strip()
        pf6_val, _ = parse_ipv6_prefix(self.cb_prefix6.currentText())
        p["ipv6_prefix"] = pf6_val if pf6_val is not None else self.cb_prefix6.currentText().strip()
        p["ipv6_gateway"] = self.ed_gw6.text().strip()
        p["ipv6_dns_mode"] = "static" if self.rb_dns6_static.isChecked() else ("auto" if self.rb_dns6_auto.isChecked() else "keep")
        p["ipv6_dns_primary"] = self.ed_dns6_1.text().strip()
        p["ipv6_dns_secondary"] = self.ed_dns6_2.text().strip()
        return p

    def _store(self):
        self.work[self.idx] = self._read()

    # ------------------------------------------------------------------ 互動
    def _update_enabled(self):
        dhcp = self.rb_dhcp.isChecked()
        for k in ("ip_address", "subnet_mask", "gateway"):
            if k in self.fields:
                self.fields[k].setEnabled(not dhcp)
                if dhcp:
                    self.fields[k].set_error(None)
        auto = self.rb_dns_auto.isChecked()
        for k in ("dns_primary", "dns_secondary"):
            if k in self.fields:
                self.fields[k].setEnabled(not auto)
                if auto:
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
        if not self._loading:
            self._live(None)

    def _touch(self, key):
        self._touched.add(key)
        self._live(key)

    def _live(self, key):
        if self._loading:
            return
        if key == "adapter_name":
            self.cb_adapter.setToolTip(self.cb_adapter.currentText())
        errs = validate_profile(self._read())
        self._show_errors(errs, only_touched=True)
        self._refresh_tab_marks(current_errs=errs)

    def _show_errors(self, errs, only_touched=False):
        for k, f in self.fields.items():
            if not f.isEnabled():
                f.set_error(None); continue
            show = (not only_touched) or k in self._touched or f.err.isVisible()
            f.set_error(errs.get(k) if show else None)
        self.adjustSize()

    def _errors_for_tab(self, i):
        return validate_profile(self.work[i])

    def _refresh_tab_marks(self, current_errs=None):
        for i, b in enumerate(self.tabs.btns):
            p = self._read() if i == self.idx else self.work[i]
            errs = current_errs if (i == self.idx and current_errs is not None) else validate_profile(p)
            b.error = bool(errs) and (i != self.idx or bool(self._touched) or b.error)
            b.dirty = p != self.original[i]
            b.setToolTip(p.get("name", "") + ("\n⚠ 有欄位需要修正" if errs else "")
                         + ("\n● 尚未儲存的變更" if b.dirty else ""))
            b.update()

    def _on_tab(self, i):
        self._store()
        self.idx = i
        self._load(i)
        self._refresh_tab_marks()
        self.lbl_msg.setText("")

    def _commit(self, apply: bool):
        self._store()
        bad = [(i, validate_profile(p)) for i, p in enumerate(self.work)]
        bad = [(i, e) for i, e in bad if e]
        if bad:
            for i, _e in bad:
                self.tabs.btns[i].error = True
            first = next((x for x in bad if x[0] == self.idx), bad[0])
            if first[0] != self.idx:
                self.idx = first[0]
                self.tabs.set_current(self.idx)
                self._load(self.idx)
            self._touched = set(first[1].keys())
            v6_err_keys = {"ipv6_address", "ipv6_prefix", "ipv6_gateway", "ipv6_dns_primary", "ipv6_dns_secondary"}
            if any(k in v6_err_keys for k in first[1]):
                self.set_proto_mode("v6")
            else:
                self.set_proto_mode("v4")
            self._show_errors(first[1], only_touched=False)
            self._refresh_tab_marks()
            ids = "、".join(str(i + 1) for i, _ in bad)
            n = sum(len(e) for _, e in bad)
            self.lbl_msg.setText(f"組別 {ids} 有 {n} 個欄位需要修正")
            w = self.fields[next(iter(first[1]))].widget
            w.setFocus()
            return
        for p in self.work:
            p["vlan_id"] = int(p.get("vlan_id") or 0)
        self.result_profiles = self.work
        self.apply_id = self.work[self.idx]["id"] if apply else None
        self.accept()

    # ------------------------------------------------------------------ 位置
    def place_near(self, main: QWidget):
        self.adjustSize()
        scr = QGuiApplication.screenAt(main.geometry().center()) or main.screen()
        a = scr.availableGeometry()
        mg = main.geometry()
        side = getattr(getattr(main, "dock", None), "side", "none")
        sz = self.sizeHint()
        if side == "right":
            x = mg.left() - sz.width() - 8
        elif side == "left":
            x = mg.right() + 8
        else:
            x = mg.center().x() - sz.width() // 2
        y = mg.top() + 20 if side != "none" else mg.center().y() - sz.height() // 2
        x = max(a.left() + 8, min(x, a.right() - sz.width() - 8))
        y = max(a.top() + 8, min(y, a.bottom() - sz.height() - 8))
        self.move(QPoint(x, y))
