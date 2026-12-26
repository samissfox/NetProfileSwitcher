# -*- coding: utf-8 -*-
"""Ping 頁：單一目標 Ping（次數 / 連續 / 逾時）＋ 同網段 C 級快速範圍輪詢（ICMP + ARP + 離線 OUI 廠牌辨識）。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QLabel, QVBoxLayout

from nettool.oui import UNKNOWN_VENDOR_LABEL, format_mac, lookup_vendor

from ..theme import C
from ..validators import (
    is_ipv4,
    is_ipv6,
    is_ipv6_ndp_target,
    is_ping_range,
    parse_ping_range,
    validate_ping_target,
)
from ..widgets import ProtoSwitch
from .base import ToolPage, field_label, seg, spin

SWEEP_CONCURRENCY = 100
SWEEP_TIMEOUT_MS = 200

_SINGLE_STATS = [
    ("sent", "傳送"),
    ("recv", "接收"),
    ("loss", "遺失"),
    ("avg", "平均"),
    ("mm", "最小/最大"),
]
_SWEEP_STATS = [
    ("sent", "已掃描"),
    ("recv", "在線"),
    ("loss", "ICMP"),
    ("avg", "僅ARP"),
    ("mm", "進度"),
]
_NDP_STATS = [
    ("sent", "鄰居"),
    ("recv", "在線"),
    ("loss", "ICMPv6"),
    ("avg", "僅NDP"),
    ("mm", "狀態"),
]


def fmt_ms(t) -> str:
    return "<1 ms" if t < 1 else f"{t:.0f} ms"


def format_sweep_line(ev: dict) -> str:
    """組合單筆在線裝置的等寬顯示列，含點擊複製 IP / MAC 與括號廠牌標示。"""
    ip = ev.get("ip", "")
    mode = ev.get("mode", "icmp")
    mac = format_mac(ev.get("mac", "")) if ev.get("mac") else ""
    vendor = (ev.get("vendor") or (lookup_vendor(mac) if mac else "")) or UNKNOWN_VENDOR_LABEL

    pad_w = 24 if ":" in ip else 15
    line = seg(f"{ip:<{pad_w}}", copy=ip)
    if mode == "arp_only":
        line += seg(" [在線 - 僅ARP]", C["warning"], bold=True)
    elif mode == "ndp_only":
        line += seg(" [在線 - 僅NDP]", C["warning"], bold=True)
    elif mode == "icmp6":
        line += seg(" [在線 - ICMPv6]", "#5EEAD4", bold=True)
    else:
        tm = ev.get("time_ms")
        ms_txt = f" {fmt_ms(tm)}" if tm is not None else ""
        col = C["success"] if (tm is None or tm < 20) else (C["text"] if tm < 100 else C["warning"])
        line += seg(" [在線 - ICMP]", C["success"], bold=True)
        if ms_txt:
            line += seg(ms_txt, col)

    if mac:
        v_col = C["warning"] if "隨機MAC" in vendor else (C["muted"] if vendor == UNKNOWN_VENDOR_LABEL else C["text2"])
        line += "  " + seg("MAC: ", C["muted"]) + seg(mac, copy=mac) + " " + seg(f"({vendor})", v_col)
    return line


class PingPage(ToolPage):
    KEY = "ping"
    protoChanged = Signal(str)

    def __init__(self, ctx, parent=None):
        super().__init__(ctx, parent)
        self.proto_mode = "v4"
        # 方案三：將 Ping 表單卡拆為左側控制列 + 右側內嵌直立 v4/v6 撥桿
        split = QHBoxLayout()
        split.setContentsMargins(0, 0, 0, 0)
        split.setSpacing(8)
        left_box = QVBoxLayout()
        left_box.setContentsMargins(0, 0, 0, 0)
        left_box.setSpacing(6)
        orig_form_l = self.form_l
        self.form_l = left_box
        self.build_target_row("例如 192.168.50.1、192.168.50.1-254 或 192.168.50.0/24")
        row = QHBoxLayout(); row.setSpacing(6)
        row.addWidget(field_label("次數", 30))
        self.sp_count = spin(1, 9999, self.cfg.get("count", 4), width=52)
        self.sp_count.setToolTip("要送出的封包數（1–9999）")
        row.addWidget(self.sp_count)
        self.cb_cont = QCheckBox("連續")
        self.cb_cont.setToolTip("持續 Ping 直到按「停止」（等同 ping -t）")
        self.cb_cont.setChecked(bool(self.cfg.get("continuous")))
        self.cb_cont.toggled.connect(lambda _on: self._sync_param_state())
        row.addWidget(self.cb_cont)
        row.addSpacing(6)
        row.addWidget(field_label("逾時"))
        self.sp_timeout = spin(100, 10000, self.cfg.get("timeout_ms", 1000), " ms", 74, 100)
        self.sp_timeout.setToolTip("單一目標 Ping 每個封包等待回覆的時間")
        row.addWidget(self.sp_timeout)
        row.addStretch(1)
        left_box.addLayout(row)

        self.lbl_range_hint = QLabel(
            f"同網段快速輪詢模式：{SWEEP_CONCURRENCY} 並發 · {SWEEP_TIMEOUT_MS}ms 逾時 · ICMP + ARP 混合探測"
        )
        self.lbl_range_hint.setProperty("role", "muted")
        self.lbl_range_hint.hide()
        left_box.addWidget(self.lbl_range_hint)

        self.proto_switch = ProtoSwitch("v4", self.form)
        self.proto_switch.protoChanged.connect(self._on_proto_switch)
        split.addLayout(left_box, 1)
        split.addWidget(self.proto_switch)
        orig_form_l.addLayout(split)
        self.form_l = orig_form_l

        self.ed_target.textChanged.connect(lambda _t: self._sync_param_state())
        self.build_output(_SINGLE_STATS,
                          "按「開始」或 Enter 開始 Ping；輸入 192.168.1.1-254（IPv4）或 ff02::1（IPv6 NDP）探索同網段裝置")
        self._reset_counts()
        self._sync_param_state()

    def _on_proto_switch(self, mode: str):
        self.set_proto_mode(mode)
        self.protoChanged.emit(self.proto_mode)

    def set_proto_mode(self, mode: str):
        target = "v6" if mode == "v6" else "v4"
        self.proto_mode = target
        self.proto_switch.set_mode(target, emit=False)
        if target == "v6":
            self.ed_target.setPlaceholderText("例如 2001:db8::1、ff02::1 (IPv6 鄰居) 或主機名稱")
        else:
            self.ed_target.setPlaceholderText("例如 192.168.50.1、192.168.50.1-254 或 192.168.50.0/24")
        self._sync_param_state()

    def inputs(self):
        return [self.ed_target, self.sp_count, self.cb_cont, self.sp_timeout, self.proto_switch]

    def _sync_param_state(self):
        if self.running:
            return
        txt = self.ed_target.text()
        range_mode = is_ping_range(txt)
        ndp_mode = is_ipv6_ndp_target(txt)
        if ndp_mode:
            self.lbl_range_hint.setText("IPv6 鄰居探索模式：ICMPv6 Multicast (ff02::1) + Windows NDP 鄰居快取 + OUI 廠牌")
        else:
            self.lbl_range_hint.setText(
                f"同網段快速輪詢模式：{SWEEP_CONCURRENCY} 並發 · {SWEEP_TIMEOUT_MS}ms 逾時 · ICMP + ARP 混合探測"
            )
        special = range_mode or ndp_mode
        self.lbl_range_hint.setVisible(special)
        self.cb_cont.setEnabled(not special)
        self.sp_timeout.setEnabled(not range_mode)
        self.sp_count.setEnabled((not special) and (not self.cb_cont.isChecked()))

    def _set_running_ui(self, on):
        super()._set_running_ui(on)
        if not on:
            self._sync_param_state()

    def _apply_stat_labels(self, pairs):
        for key, title in pairs:
            self.stats[key].set_label(title)

    def _populate_fill(self):
        super()._populate_fill()
        st = self.ctx.get_status() or {}
        first_act = self.fill_menu.actions()[0] if self.fill_menu.actions() else None
        extra_actions = []
        if self.proto_mode == "v6":
            act_ndp = self.fill_menu.addAction("IPv6 同網段鄰居探索　ff02::1")
            act_ndp.triggered.connect(lambda _=False: self.set_target("ff02::1"))
            extra_actions.append(act_ndp)
            gw6 = (st.get("ipv6_gateway") or "").strip()
            if is_ipv6(gw6, allow_zone=True):
                act_gw6 = self.fill_menu.addAction(f"IPv6 預設閘道　{gw6}")
                act_gw6.triggered.connect(lambda _=False, x=gw6: self.set_target(x))
                extra_actions.append(act_gw6)
            ip6 = (st.get("ipv6_address") or "").strip()
            if is_ipv6(ip6, allow_zone=True):
                act_ip6 = self.fill_menu.addAction(f"本機 IPv6 位址　{ip6}")
                act_ip6.triggered.connect(lambda _=False, x=ip6: self.set_target(x))
                extra_actions.append(act_ip6)
        else:
            ip = (st.get("ip_address") or "").strip()
            if is_ipv4(ip):
                subnet_range = ".".join(ip.split(".")[:3]) + ".1-254"
                act = self.fill_menu.addAction(f"目前網段快速掃描　{subnet_range}")
                act.triggered.connect(lambda _=False, x=subnet_range: self.set_target(x))
                extra_actions.append(act)
        if extra_actions and first_act is not None:
            for act in extra_actions:
                self.fill_menu.removeAction(act)
                self.fill_menu.insertAction(first_act, act)
            self.fill_menu.insertSeparator(first_act)

    def validate(self):
        return validate_ping_target(self.ed_target.text())

    def save_inputs(self):
        self.cfg.update(count=self.sp_count.value(), continuous=self.cb_cont.isChecked(),
                        timeout_ms=self.sp_timeout.value())

    def _reset_counts(self):
        self.sent = self.recv = 0
        self.times: list[float] = []
        self.count = 0
        self.sweep_mode = False
        self.ndp_mode = False
        self.sweep_total = 0
        self.scanned = 0
        self.online_count = 0
        self.icmp_count = 0
        self.arp_only_count = 0
        self.sweep_online: list[dict] = []

    def build_job(self):
        target = self.ed_target.text().strip()
        be = self.ctx.backend
        if is_ipv6_ndp_target(target):
            self._next_sweep = True
            self._next_ndp = True
            self._next_sweep_total = 0
            timeout = self.sp_timeout.value()
            return lambda cancel, emit: be.ping_ndp(target, timeout, cancel, emit)
        if is_ping_range(target):
            ips = parse_ping_range(target)
            self._next_sweep = True
            self._next_ndp = False
            self._next_sweep_total = len(ips)
            return lambda cancel, emit: be.ping_sweep(
                target, ips, SWEEP_TIMEOUT_MS, SWEEP_CONCURRENCY, cancel, emit
            )
        self._next_sweep = False
        self._next_ndp = False
        self._next_sweep_total = 0
        count = 0 if self.cb_cont.isChecked() else self.sp_count.value()
        timeout = self.sp_timeout.value()
        self.count = count
        fam = "ipv6" if (self.proto_mode == "v6" or is_ipv6(target, allow_zone=True)) else "auto"
        return lambda cancel, emit: be.ping(target, count, timeout, cancel, emit, family=fam)

    def on_start(self):
        c = self.count
        is_sweep = getattr(self, "_next_sweep", False)
        is_ndp = getattr(self, "_next_ndp", False)
        total = getattr(self, "_next_sweep_total", 0)
        self._reset_counts()
        self.count = c
        self.sweep_mode = is_sweep
        self.ndp_mode = is_ndp
        self.sweep_total = total
        self._apply_stat_labels(_NDP_STATS if is_ndp else (_SWEEP_STATS if is_sweep else _SINGLE_STATS))
        from PySide6.QtWidgets import QTextBrowser
        self.log.setLineWrapMode(
            QTextBrowser.LineWrapMode.WidgetWidth if is_sweep else QTextBrowser.LineWrapMode.NoWrap
        )
        if self.log.toPlainText():
            self.log.add("")
        self.stats.reset()
        if is_sweep:
            self.progress.set_value(0.0)
        else:
            self.progress.set_value(None if self.count == 0 else 0.0)
        self.lbl_info.setText("")

    # ---- 事件 -------------------------------------------------------------
    def handle(self, ev):
        t = ev.get("type")
        if t == "ndp_start":
            self.ndp_mode = True
            self.sweep_total = int(ev.get("total") or 0)
            head = seg(f"IPv6 鄰居探索 {ev.get('target', 'ff02::1')}", C["text"], bold=True)
            meta = f"  偵測到 {self.sweep_total} 筆 NDP 鄰居快取（ICMPv6 + NDP）"
            self.log.add(head + seg(meta, C["muted"]))
        elif t == "sweep_start":
            self.sweep_total = int(ev.get("total") or self.sweep_total)
            head = seg(f"網段掃描 {ev.get('target', '')}", C["text"], bold=True)
            meta = (
                f"  共 {self.sweep_total} 個 IP · {ev.get('concurrency', SWEEP_CONCURRENCY)} 並發"
                f" · {ev.get('timeout_ms', SWEEP_TIMEOUT_MS)}ms（ICMP + ARP）"
            )
            self.log.add(head + seg(meta, C["muted"]))
        elif t == "sweep_host":
            self.scanned += 1
            if ev.get("online"):
                self.online_count += 1
                if ev.get("mode") in ("arp_only", "ndp_only"):
                    self.arp_only_count += 1
                else:
                    self.icmp_count += 1
                self.sweep_online.append(ev)
                self.log.add(format_sweep_line(ev))
        elif t == "start":
            n = "連續" if self.count == 0 else f"{self.count} 次"
            tgt = ev["target"]
            head = seg(f"Ping {tgt}", C["text"], bold=True)
            if tgt != ev["ip"]:
                head += seg(" [") + seg(ev["ip"], copy=ev["ip"]) + seg("]")
            self.log.add(head + seg(f"  {ev.get('bytes', 32)} 位元組 · {n}", C["muted"]))
        elif t == "reply":
            self.sent += 1; self.recv += 1; self.times.append(ev["time_ms"])
            tm = ev["time_ms"]
            col = C["success"] if tm < 20 else (C["text"] if tm < 100 else C["warning"])
            ttl_val = ev.get("ttl")
            ttl_seg = seg(f"  TTL={ttl_val}", C["muted"]) if ttl_val is not None else ""
            self.log.add(seg(f"{ev['seq']:>4}  ") + seg(f"{ev['ip']:<15}", copy=ev["ip"])
                         + seg(f"  {ev.get('bytes', 32):>3}B") + seg(f"  {fmt_ms(tm):>6}", col)
                         + ttl_seg)
        elif t == "timeout":
            self.sent += 1
            self.log.add(seg(f"{ev['seq']:>4}  ") + seg(ev.get("message") or "要求等候逾時", C["warning"]))
        elif t == "error":
            self.sent += 1
            self.log.add(seg(f"{ev['seq']:>4}  ") + seg(ev.get("message") or "錯誤", C["danger"]))

    def after_batch(self):
        s = self.stats
        if self.sweep_mode:
            tot = self.sweep_total or 1
            pct = min(100, round(self.scanned * 100 / tot))
            s["sent"].set(f"{self.scanned}/{self.sweep_total}", tip=f"已掃描 {self.scanned} / {self.sweep_total} 個 IP")
            s["recv"].set(self.online_count, C["success"] if self.online_count else C["text"],
                          f"共偵測到 {self.online_count} 台在線裝置")
            s["loss"].set(self.icmp_count, C["success"] if self.icmp_count else C["muted"],
                          "ICMP 正常回應裝置數")
            s["avg"].set(self.arp_only_count, C["warning"] if self.arp_only_count else C["muted"],
                         "僅 ARP 回應（ICMP 關閉）裝置數")
            s["mm"].set(f"{pct}%", C["primary_h"] if self.running else C["text2"])
            self.progress.set_value(self.scanned / tot)
            if self.running:
                self.lbl_info.setText(f"已掃描 {self.scanned}/{self.sweep_total} · 在線 {self.online_count} 台")
            return

        s["sent"].set(self.sent)
        s["recv"].set(self.recv, C["success"] if self.recv else C["text"])
        if self.sent:
            lost = self.sent - self.recv
            pct = round(lost * 100 / self.sent)
            s["loss"].set(f"{pct}%", C["success"] if pct == 0 else (C["danger"] if pct == 100 else C["warning"]),
                          f"遺失 {lost} / {self.sent}")
        if self.times:
            avg = sum(self.times) / len(self.times)
            s["avg"].set(fmt_ms(avg).replace(" ", ""))
            s["mm"].set(f"{min(self.times):.0f}–{max(self.times):.0f}", tip="最小 – 最大（ms）")
        if self.count:
            self.progress.set_value(self.sent / self.count)
        self.lbl_info.setText(f"第 {self.sent} 筆" if self.running else "")

    def on_finished(self, cancelled, error):
        self.after_batch()
        if self.sweep_mode:
            ratio = (self.scanned / self.sweep_total) if self.sweep_total else 0.0
            self.progress.set_value(1.0 if not cancelled and not error else ratio, active=False)
            if self.ndp_mode:
                status_txt = "已中斷" if cancelled else "探索完成"
                self.log.add(seg(
                    f"── {status_txt}：在線 IPv6 鄰居 {self.online_count} 台（ICMPv6 {self.icmp_count} · 僅NDP {self.arp_only_count}）",
                    C["text2"],
                ))
            elif self.scanned or self.online_count:
                status_txt = "已中斷" if cancelled else "掃描完成"
                self.log.add(seg(
                    f"── {status_txt}：已掃描 {self.scanned} / {self.sweep_total}，"
                    f"在線 {self.online_count} 台（ICMP {self.icmp_count} · 僅ARP {self.arp_only_count}）",
                    C["text2"],
                ))
            self.lbl_info.setText(f"{'已停止 · ' if cancelled else ''}在線 {self.online_count} 台 · 耗時 {self.elapsed():.1f} s")
            return

        self.progress.set_value(1.0 if not cancelled and not error else
                                (self.sent / self.count if self.count else 0), active=False)
        if self.sent:
            lost = self.sent - self.recv
            pct = round(lost * 100 / self.sent)
            self.log.add(seg(f"── 傳送 {self.sent}，接收 {self.recv}，遺失 {lost} ({pct}%)", C["text2"]))
            if self.times:
                self.log.add(seg(f"   最小 {min(self.times):.0f} / 平均 "
                                 f"{sum(self.times) / len(self.times):.0f} / 最大 {max(self.times):.0f} ms",
                                 C["text2"]))
        self.lbl_info.setText(f"{'已停止 · ' if cancelled else ''}耗時 {self.elapsed():.1f} s")
