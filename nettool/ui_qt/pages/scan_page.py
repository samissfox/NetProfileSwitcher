# -*- coding: utf-8 -*-
"""Port 掃描頁：預設組合 / 自訂範圍、逾時、併發上限；預設只列出開放的 Port。"""
from __future__ import annotations

from PySide6.QtCore import Qt, Signal
from PySide6.QtWidgets import QCheckBox, QComboBox, QHBoxLayout, QLabel, QLineEdit, QVBoxLayout

from ..net_tools import COMMON_PORTS, TNC_MAX_PORTS
from ..theme import C, font
from ..validators import parse_ports, validate_host, validate_ports
from ..widgets import ChevronCombo, ProtoSwitch
from .base import LogView, ToolPage, field_label, seg, spin

PRESETS = [
    ("common", f"常用通道（{len(COMMON_PORTS)}）", ",".join(map(str, COMMON_PORTS))),
    ("well", "1–1024", "1-1024"),
    ("all", "全部 1–65535", "1-65535"),
    ("custom", "自訂", None),
]
STATE_TXT = {"open": ("開放", "success"), "closed": ("關閉", "dim"), "filtered": ("過濾", "warning")}
MAX_SHOWN = 1500


def _layout_containing(widget):
    """巢狀 layout 裡，真正管理 widget 的那一層。"""
    def walk(layout):
        if layout is None:
            return None
        for index in range(layout.count()):
            item = layout.itemAt(index)
            if item.widget() is widget:
                return layout
            found = walk(item.layout())
            if found is not None:
                return found
        return None

    found = walk(widget.parentWidget().layout())
    if found is None:
        raise RuntimeError("找不到記錄區的版面")
    return found


def _compact_hops(hops: list[str]) -> str:
    labeled = [f"{index} {hop}" for index, hop in enumerate(hops, 1)]
    if len(labeled) <= 4:
        return " → ".join(labeled)
    return " → ".join(labeled[:3] + ["…", labeled[-1]])


Combo = ChevronCombo


class ScanPage(ToolPage):
    KEY = "scan"
    POLL_MS = 80
    protoChanged = Signal(str)

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.proto_mode = "v4"
        split = QHBoxLayout()
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(8)
        left_box = QVBoxLayout()
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(6)
        orig_form_l = self.form_l
        self.form_l = left_box
        self.build_target_row("IPv4 / IPv6 位址或主機名稱")
        # Port 列
        row = QHBoxLayout(); row.setSpacing(6)
        row.addWidget(field_label("Port", 30))
        self.cb_preset = Combo(); self.cb_preset.setProperty("compact", True)
        for key, label, _ in PRESETS:
            self.cb_preset.addItem(label, key)
        self.cb_preset.setFixedWidth(120)
        row.addWidget(self.cb_preset)
        self.ed_ports = QLineEdit(); self.ed_ports.setProperty("compact", True)
        self.ed_ports.setFont(font(12, 500, mono=True))
        self.ed_ports.setPlaceholderText("22,80,443,8000-8100")
        row.addWidget(self.ed_ports, 1)
        left_box.addLayout(row)
        # 參數列
        row2 = QHBoxLayout(); row2.setSpacing(6)
        row2.addWidget(field_label("逾時", 30))
        self.sp_timeout = spin(50, 5000, self.cfg.get("timeout_ms", 400), " ms", 70, 50)
        self.sp_timeout.setToolTip("每個 Port 的連線逾時（越短越快，但可能漏掉慢速主機）")
        row2.addWidget(self.sp_timeout)
        row2.addSpacing(4)
        row2.addWidget(field_label("併發"))
        self.sp_conc = spin(1, 500, self.cfg.get("concurrency", 100), width=46, step=10)
        self.sp_conc.setToolTip("同時連線數上限（1–500）")
        row2.addWidget(self.sp_conc)
        self.lbl_count = QLabel(""); self.lbl_count.setProperty("role", "dim")
        row2.addSpacing(4)
        row2.addWidget(self.lbl_count, 1)
        left_box.addLayout(row2)
        row3 = QHBoxLayout(); row3.setSpacing(6)
        self.cb_tnc = QCheckBox("Test-NetConnection -Port")
        self.cb_tnc.setObjectName("BtnTnc")
        self.cb_tnc.setToolTip(
            "進階：用 Test-NetConnection -Port 做 TCP 三次握手，確認有程式在 Listen，"
            "並顯示 DNS 解析與路由追蹤。逐一測試，一次最多 64 個 Port。"
        )
        self.cb_tnc.setChecked(bool(self.cfg.get("tnc")))
        self.cb_tnc.toggled.connect(self._on_tnc)
        row3.addWidget(self.cb_tnc)
        self.lbl_tnc = QLabel("三次握手 · DNS · 路由")
        self.lbl_tnc.setProperty("role", "dim")
        row3.addWidget(self.lbl_tnc)
        row3.addStretch(1)
        left_box.addLayout(row3)
        self.proto_switch = ProtoSwitch("v4", self.form)
        self.proto_switch.protoChanged.connect(self._on_proto_switch)
        split.addLayout(left_box, 1)
        split.addWidget(self.proto_switch)
        orig_form_l.addLayout(split)
        self.form_l = orig_form_l
        self.sp_conc.setEnabled(not self.cb_tnc.isChecked())

        self.build_output([("pct", "進度"), ("open", "開放"), ("closed", "關閉"), ("filtered", "過濾")],
                          "按「開始」掃描；預設只列出開放的 Port，點 Port 可複製 IP:Port")
        self.detail = LogView("")
        self.detail.setObjectName("TncDetail")
        self.detail.setMinimumHeight(0)
        self.detail.setMaximumHeight(124)
        self.detail.setFrameShape(self.detail.Shape.NoFrame)
        self.detail.document().setDocumentMargin(6)
        self.detail.setLineWrapMode(self.detail.LineWrapMode.WidgetWidth)
        self.detail.setVerticalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail.setHorizontalScrollBarPolicy(Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
        self.detail.hide()
        log_layout = _layout_containing(self.log)
        log_layout.insertWidget(log_layout.indexOf(self.log), self.detail)
        self.cb_all = QCheckBox("顯示全部")
        self.cb_all.setToolTip("同時列出關閉（RST）與過濾（逾時無回應）的 Port")
        self.cb_all.setChecked(bool(self.cfg.get("show_closed")))
        self.cb_all.toggled.connect(self._on_show_all)
        self.head_extra.insertWidget(2, self.cb_all)

        # 初始值
        preset = self.cfg.get("preset", "common")
        idx = max(0, self.cb_preset.findData(preset))
        self.cb_preset.setCurrentIndex(idx)
        if preset == "custom":
            self.ed_ports.setText(self.cfg.get("ports", ""))
        else:
            self.ed_ports.setText(PRESETS[idx][2])
        self.cb_preset.currentIndexChanged.connect(self._on_preset)
        self.ed_ports.textEdited.connect(self._on_ports_edited)
        self.ed_ports.textChanged.connect(self._update_count)
        self.ed_ports.returnPressed.connect(self.toggle)
        self._update_count()
        self.results: dict[int, dict] = {}
        self.total = 0
        self.ip = ""
        self._dirty = False
        self.tnc = False
        self.dns_line = ""
        self.route_line = ""
        self.route_hops: list[str] = []
        self.route_ping = None
        self.route_source = ""
        self.route_iface = ""
        self._log_pinned_top = False

    def _on_proto_switch(self, mode: str):
        self.set_proto_mode(mode)
        self.protoChanged.emit(self.proto_mode)

    def set_proto_mode(self, mode: str):
        self.proto_mode = "v6" if mode == "v6" else "v4"
        self.proto_switch.set_mode(self.proto_mode, emit=False)
        if self.proto_mode == "v6":
            self.ed_target.setPlaceholderText("例如 2001:db8::1、fe80::1 或主機名稱")
        else:
            self.ed_target.setPlaceholderText("IPv4 位址或主機名稱")

    def inputs(self):
        return [self.ed_target, self.cb_preset, self.ed_ports, self.sp_timeout, self.sp_conc, self.cb_tnc, self.proto_switch]

    def _set_running_ui(self, on):
        super()._set_running_ui(on)
        if not on:
            self.sp_conc.setEnabled(not self.cb_tnc.isChecked())

    def _on_tnc(self, on):
        self.sp_conc.setEnabled(not on and not self.running)
        self._update_count()

    # ---- 輸入 -------------------------------------------------------------
    def _on_preset(self, i):
        txt = PRESETS[i][2]
        if txt is not None:
            self.ed_ports.setText(txt)
        else:
            self.ed_ports.setFocus(); self.ed_ports.selectAll()

    def _on_ports_edited(self, _t):
        i = self.cb_preset.findData("custom")
        if self.cb_preset.currentIndex() != i:
            self.cb_preset.blockSignals(True); self.cb_preset.setCurrentIndex(i); self.cb_preset.blockSignals(False)

    def _update_count(self):
        err = validate_ports(self.ed_ports.text())
        self.ed_ports.setToolTip(self.ed_ports.text() if not err else err)
        if err:
            self.lbl_count.setText("Port 格式錯誤")
            self.lbl_count.setStyleSheet(f"color:{C['danger']};")
        else:
            n = len(parse_ports(self.ed_ports.text()))
            if self.cb_tnc.isChecked() and n > TNC_MAX_PORTS:
                self.lbl_count.setText(f"共 {n:,} 個，進階最多 {TNC_MAX_PORTS}")
                self.lbl_count.setStyleSheet(f"color:{C['warning']};")
            else:
                self.lbl_count.setText(f"共 {n:,} 個")
                self.lbl_count.setStyleSheet("")
        if self.ed_ports.property("error") and not err:
            self._mark_ports(False)

    def _mark_ports(self, on):
        self.ed_ports.setProperty("error", on)
        self.ed_ports.style().unpolish(self.ed_ports); self.ed_ports.style().polish(self.ed_ports)

    def start(self):
        # Port 錯誤時不要把目標欄標紅
        err = validate_host(self.ed_target.text())
        perr = validate_ports(self.ed_ports.text())
        if not err and perr:
            self._mark_ports(True)
            self.lbl_err.setText(f"✕  {perr}"); self.lbl_err.show()
            self.ed_ports.setFocus()
            return
        if not err and not perr and self.cb_tnc.isChecked():
            count = len(parse_ports(self.ed_ports.text()))
            if count > TNC_MAX_PORTS:
                self._mark_ports(True)
                self.lbl_err.setText(f"✕  Test-NetConnection 一次最多 {TNC_MAX_PORTS} 個 Port。")
                self.lbl_err.show()
                self.ed_ports.setFocus()
                return
        super().start()

    def validate(self):  # 目標驗證（Port 已在 start() 檢查）
        return validate_host(self.ed_target.text())

    def save_inputs(self):
        self.cfg.update(preset=self.cb_preset.currentData(), ports=self.ed_ports.text().strip(),
                        timeout_ms=self.sp_timeout.value(), concurrency=self.sp_conc.value(),
                        show_closed=self.cb_all.isChecked(), tnc=self.cb_tnc.isChecked())

    def build_job(self):
        target = self.ed_target.text().strip()
        ports = parse_ports(self.ed_ports.text())
        self.total = len(ports)
        tmo, conc = self.sp_timeout.value(), self.sp_conc.value()
        mode = "tnc" if self.cb_tnc.isChecked() else "connect"
        be = self.ctx.backend
        fam = "ipv6" if (self.proto_mode == "v6" or ":" in target) else "auto"
        return lambda cancel, emit: be.scan_ports(target, ports, tmo, conc, cancel, emit, mode, family=fam)

    # ---- 執行 -------------------------------------------------------------
    def on_start(self):
        self.results = {}
        self.counts = {"open": 0, "closed": 0, "filtered": 0}
        self.head_line = ""
        self.ip = ""
        self.stats.reset()
        self.progress.set_value(0.0)
        self.lbl_info.setText("")
        self._dirty = True
        self.tnc = self.cb_tnc.isChecked()
        self.dns_line = ""
        self.route_line = ""
        self.route_hops = []
        self.route_ping = None
        self.route_source = ""
        self.route_iface = ""
        self._log_pinned_top = False
        self.detail.hide()
        self.detail.clear()

    def handle(self, ev):
        t = ev.get("type")
        if t == "start":
            self.ip = ev["ip"]
            self.tnc = ev.get("mode") == "tnc"
            tgt = ev["target"]
            h = seg(f"掃描 {tgt}", C["text"], bold=True)
            if tgt != self.ip:
                h += seg(" [") + seg(self.ip, copy=self.ip) + seg("]")
            if self.tnc:
                extra = "Test-NetConnection -Port · TCP 三次握手"
            else:
                extra = f"逾時 {self.sp_timeout.value()} ms · 併發 {self.sp_conc.value()}"
            self.head_line = h + "<br>" + seg(
                f"{ev.get('total', self.total):,} 個 Port · {extra}", C["muted"])
            self._dirty = True
        elif t == "dns":
            if ev.get("ip"):
                self.ip = ev["ip"]
            addrs = [a for a in (ev.get("addresses") or []) if a]
            shown = "、".join(addrs) if addrs else (ev.get("ip") or "無法解析")
            line = seg("DNS  ", C["dim"]) + seg(str(ev.get("name") or ""), C["text"])
            if shown and shown != ev.get("name"):
                line += seg("  →  ") + seg(shown, copy=ev.get("ip") or shown, bold=True)
            if ev.get("succeeded") is False:
                line += seg("  解析失敗", C["danger"])
            self.dns_line = line
            self._dirty = True
        elif t == "route":
            hops = [hop for hop in (ev.get("hops") or []) if hop]
            line = seg("路由  ", C["dim"])
            if not hops:
                line += seg("沒有路由資料", C["warning"])
            else:
                for index, hop in enumerate(hops, 1):
                    line += "<br>" + seg(f"  {index}  ", C["dim"]) + seg(str(hop), copy=str(hop))
            ping = ev.get("ping")
            if ping is True:
                line += seg("   Ping 成功", C["success"])
            elif ping is False:
                line += seg("   Ping 失敗", C["warning"])
            source = ev.get("source") or ""
            iface = ev.get("interface") or ""
            self.route_hops = [str(hop) for hop in hops]
            self.route_ping = ping
            self.route_source = str(source)
            self.route_iface = str(iface)
            if source or iface:
                line += "<br>" + seg("來源  ", C["dim"]) + seg(source or "—", copy=source or "")
                if iface:
                    line += seg(f"  {iface}", C["muted"])
            self.route_line = line
            self._dirty = True
        elif t == "port":
            self.results[ev["port"]] = ev
            self.counts[ev["state"]] = self.counts.get(ev["state"], 0) + 1
            if ev["state"] == "open" or self.cb_all.isChecked():
                self._dirty = True

    def _line(self, ev) -> str:
        p = ev["port"]
        txt, ck = STATE_TXT.get(ev["state"], (ev["state"], "text"))
        if ev.get("handshake"):
            txt = "在聽" if ev["state"] == "open" else ("未聽" if ev["state"] == "closed" else "無回應")
        addr = f"{self.ip}:{p}" if self.ip else str(p)
        is_open = ev["state"] == "open"
        line = seg(f"{p:>5}", C["text"] if is_open else C["muted"], bold=is_open, copy=addr) \
            + seg("/tcp  ", C["dim"]) + seg(txt, C[ck], bold=is_open) \
            + seg(f"  {(ev.get('service') or '—'):<11}", C["text"] if is_open else C["muted"])
        if ev.get("handshake"):
            line += seg("  三次握手成功" if is_open else "  三次握手失敗",
                        C["success"] if is_open else C["warning"])
        if is_open and ev.get("ms") is not None:
            line += seg(f"  {float(ev['ms']):.0f} ms", C["dim"])
        return line

    def _route_pin(self) -> str:
        if not self.route_hops:
            line = seg("路由  ", C["dim"]) + seg("沒有路由資料", C["warning"])
        else:
            line = seg("路由  ", C["dim"]) + seg(_compact_hops(self.route_hops))
        if self.route_ping is True:
            line += seg("   Ping 成功", C["success"])
        elif self.route_ping is False:
            line += seg("   Ping 失敗", C["warning"])
        if self.route_source or self.route_iface:
            line += "<br>" + seg("來源  ", C["dim"]) + seg(self.route_source or "—")
            if self.route_iface:
                line += seg(f"  {self.route_iface}", C["muted"])
        return line

    def _render(self, final=False):
        pinned = []
        if self.tnc:
            if self.head_line:
                pinned.append(self.head_line)
            if self.dns_line:
                pinned.append(self.dns_line)
            if self.route_hops or self.route_line:
                pinned.append(self._route_pin())
        if pinned:
            self.detail.set_lines(pinned)
            self.detail.show()
            width = self.detail.viewport().width() or 360
            self.detail.document().setTextWidth(width)
            height = int(self.detail.document().size().height()) + 10
            capped = max(36, min(124, height))
            self.detail.setFixedHeight(capped)
            self.detail.setVerticalScrollBarPolicy(
                Qt.ScrollBarPolicy.ScrollBarAsNeeded if capped >= 124
                else Qt.ScrollBarPolicy.ScrollBarAlwaysOff)
            self.detail.verticalScrollBar().setValue(0)
            if self.route_hops:
                self.detail.setToolTip("\n".join(
                    f"{index}  {hop}" for index, hop in enumerate(self.route_hops, 1)))
        else:
            self.detail.clear()
            self.detail.hide()
            self.detail.setFixedHeight(0)
        lines = [] if pinned else ([self.head_line] if self.head_line else [])
        show_all = self.cb_all.isChecked()
        items = sorted(self.results.values(), key=lambda e: e["port"])
        if not show_all:
            items = [e for e in items if e["state"] == "open"]
        if items:
            lines.append(seg(" Port      狀態  服務", C["dim"]))
        for e in items[:MAX_SHOWN]:
            lines.append(self._line(e))
        if len(items) > MAX_SHOWN:
            lines.append(seg(f"… 另有 {len(items) - MAX_SHOWN:,} 筆未顯示", C["dim"]))
        if final and not any(e["state"] == "open" for e in self.results.values()):
            lines.append(seg("沒有發現開放的 Port", C["warning"]))
        if final:
            lines.append(self.summary_line)
        self.log.set_lines(lines)
        if lines and not self._log_pinned_top:
            self.log.verticalScrollBar().setValue(0)
            self._log_pinned_top = True
        self._dirty = False

    def after_batch(self):
        done = len(self.results)
        tot = self.total or 1
        s = self.stats
        s["pct"].set(f"{int(done * 100 / tot)}%", tip=f"{done:,} / {self.total:,}")
        s["open"].set(self.counts["open"], C["success"] if self.counts["open"] else C["text"])
        s["closed"].set(self.counts["closed"], C["muted"])
        s["filtered"].set(self.counts["filtered"], C["warning"] if self.counts["filtered"] else C["muted"])
        self.progress.set_value(done / tot)
        self.lbl_info.setText(f"{done:,}/{self.total:,} · {self.elapsed():.1f}s")
        if self._dirty:
            self._render()

    @property
    def summary_line(self):
        done = len(self.results)
        if self.tnc:
            detail = (f"   在聽 {self.counts['open']}、未聽 {self.counts['closed']:,}、"
                      f"無回應 {self.counts['filtered']:,}")
        else:
            detail = (f"   開放 {self.counts['open']}、關閉 {self.counts['closed']:,}、"
                      f"過濾 {self.counts['filtered']:,}")
        return (seg(f"── 已掃描 {done:,} / {self.total:,}，耗時 {self.elapsed():.1f} s", C["text2"]) + "<br>"
                + seg(detail, C["text2"]))

    def on_finished(self, cancelled, error):
        if not hasattr(self, "counts"):
            return
        self.after_batch()
        self._render(final=not error)
        if error:
            self.log.add(seg(f"✕ {error}", C["danger"]))
        self.progress.set_value(len(self.results) / (self.total or 1), active=False)
        self.lbl_info.setText(f"{'已停止 · ' if cancelled else ''}{len(self.results):,}/{self.total:,} · "
                              f"{self.elapsed():.1f}s")

    def _on_show_all(self, on):
        self.cfg["show_closed"] = on
        if self.results:
            self._render(final=not self.running)

    def _copy_all(self):
        from PySide6.QtWidgets import QApplication, QToolTip
        parts = []
        if not self.detail.isHidden() and self.detail.toPlainText().strip():
            plain = self.detail.toPlainText().strip()
            if plain:
                parts.append(plain)
        log_text = self.log.toPlainText().strip()
        if log_text:
            parts.append(log_text)
        if parts:
            QApplication.clipboard().setText("\n".join(parts))
            QToolTip.showText(self.btn_copy.mapToGlobal(self.btn_copy.rect().center()),
                              "已複製全部結果", self.btn_copy)

    def on_clear(self):
        self.results = {}
        self.dns_line = ""
        self.route_line = ""
        self.route_hops = []
        self.route_ping = None
        self.route_source = ""
        self.route_iface = ""
        self._log_pinned_top = False
        self.detail.hide()
        self.detail.clear()
