# -*- coding: utf-8 -*-
"""Tracert 頁：躍點 / 逾時 / 解析主機名，對齊的躍點表。"""
from __future__ import annotations

from PySide6.QtCore import Signal
from PySide6.QtWidgets import QCheckBox, QHBoxLayout, QVBoxLayout

from ..theme import C
from ..widgets import ProtoSwitch
from .base import ToolPage, field_label, seg, spin


def rtt_txt(v) -> str:
    if v is None:
        return "*"
    return "<1ms" if v < 1 else f"{v:.0f}ms"


class TracertPage(ToolPage):
    KEY = "tracert"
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
        self.build_target_row("例如 8.8.8.8、2001:4860:4860::8888 或 google.com")
        row = QHBoxLayout(); row.setSpacing(6)
        row.addWidget(field_label("最多", 30))
        self.sp_hops = spin(1, 64, self.cfg.get("max_hops", 30), " 躍點", 64)
        self.sp_hops.setToolTip("最大躍點數（tracert -h）")
        row.addWidget(self.sp_hops)
        row.addSpacing(6)
        row.addWidget(field_label("逾時"))
        self.sp_timeout = spin(100, 10000, self.cfg.get("timeout_ms", 1000), " ms", 74, 100)
        self.sp_timeout.setToolTip("每個探測封包等待時間（tracert -w）")
        row.addWidget(self.sp_timeout)
        row.addSpacing(6)
        self.cb_resolve = QCheckBox("解析主機名")
        self.cb_resolve.setToolTip("反查每個躍點的主機名稱（較慢；不勾選 = tracert -d）")
        self.cb_resolve.setChecked(bool(self.cfg.get("resolve")))
        row.addWidget(self.cb_resolve)
        row.addStretch(1)
        left_box.addLayout(row)
        self.proto_switch = ProtoSwitch("v4", self.form)
        self.proto_switch.protoChanged.connect(self._on_proto_switch)
        split.addLayout(left_box, 1)
        split.addWidget(self.proto_switch)
        orig_form_l.addLayout(split)
        self.form_l = orig_form_l
        self.build_output([("hops", "躍點"), ("lost", "逾時躍點"), ("last", "最後延遲"),
                           ("state", "狀態")],
                          "按「開始」追蹤路由；點位址可複製")
        self.hops = 0

    def _on_proto_switch(self, mode: str):
        self.set_proto_mode(mode)
        self.protoChanged.emit(self.proto_mode)

    def inputs(self):
        return [self.ed_target, self.sp_hops, self.sp_timeout, self.cb_resolve, self.proto_switch]

    def save_inputs(self):
        self.cfg.update(max_hops=self.sp_hops.value(), timeout_ms=self.sp_timeout.value(),
                        resolve=self.cb_resolve.isChecked())

    def set_proto_mode(self, mode: str):
        self.proto_mode = "v6" if mode == "v6" else "v4"
        self.proto_switch.set_mode(self.proto_mode, emit=False)
        if self.proto_mode == "v6":
            self.ed_target.setPlaceholderText("例如 2001:4860:4860::8888、fe80::1 或主機名稱")
        else:
            self.ed_target.setPlaceholderText("例如 8.8.8.8、192.168.50.1 或 google.com")

    def build_job(self):
        target = self.ed_target.text().strip()
        hops, tmo, res = self.sp_hops.value(), self.sp_timeout.value(), self.cb_resolve.isChecked()
        be = self.ctx.backend
        fam = "ipv6" if (self.proto_mode == "v6" or ":" in target) else "auto"
        return lambda cancel, emit: be.tracert(target, hops, tmo, res, cancel, emit, family=fam)

    def on_start(self):
        self.hops = self.lost = 0
        self.last_rtt = None
        self.reached = None
        self.dest_ip = ""
        if self.log.toPlainText():
            self.log.add("")
        self.stats.reset()
        self.stats["state"].set("追蹤中", C["primary_h"])
        self.progress.set_value(None)
        self.lbl_info.setText("")

    def handle(self, ev):
        t = ev.get("type")
        if t == "start":
            self.dest_ip = ev["ip"]
            head = seg(f"Tracert {ev['target']}", C["text"], bold=True)
            if ev["target"] != ev["ip"]:
                head += seg(" [") + seg(ev["ip"], copy=ev["ip"]) + seg("]")
            self.log.add(head + seg(f"  最多 {ev.get('max_hops', 30)} 躍點", C["muted"]))
            self.log.add(seg(" #  RTT1  RTT2  RTT3  位址 / 主機名稱", C["dim"]))
        elif t == "hop":
            self.hops = ev["hop"]
            rtts = ev.get("rtts") or [None] * 3
            parts = seg(f"{ev['hop']:>2} ", C["text2"])
            for v in rtts:
                parts += seg(f"{rtt_txt(v):>5} ", C["warning"] if v is None else
                             (C["text"] if v < 100 else C["warning"]))
            ip, host = ev.get("ip") or "", ev.get("host") or ""
            if not ip:
                self.lost += 1
                parts += seg(" 要求等候逾時", C["dim"])
            else:
                ok = [v for v in rtts if v is not None]
                if ok:
                    self.last_rtt = sum(ok) / len(ok)
                is_dest = ip == self.dest_ip
                parts += seg(" ") + seg(f"{ip:<15}" if host else ip, copy=ip, bold=is_dest)
                if host:
                    parts += seg(f"  {host}", C["success"] if is_dest else C["muted"])
            self.log.add(parts)
        elif t == "done":
            self.reached = bool(ev.get("reached"))

    def after_batch(self):
        s = self.stats
        s["hops"].set(self.hops)
        s["lost"].set(self.lost, C["warning"] if self.lost else C["text"])
        if self.last_rtt is not None:
            s["last"].set("<1ms" if self.last_rtt < 1 else f"{self.last_rtt:.0f}ms")

    def on_finished(self, cancelled, error):
        self.after_batch()
        st = self.stats["state"]
        if error:
            st.set("錯誤", C["danger"])
        elif cancelled:
            st.set("已停止", C["warning"])
        elif self.reached:
            st.set("已到達", C["success"])
            self.log.add(seg(f"── 追蹤完成：{self.hops} 個躍點到達目標", C["text2"]))
        else:
            st.set("未到達", C["warning"])
            self.log.add(seg(f"── 在 {self.hops} 個躍點內未到達目標", C["warning"]))
        self.progress.set_value(1.0 if self.reached else 0.0, active=False)
        self.lbl_info.setText(f"耗時 {self.elapsed():.1f} s")
