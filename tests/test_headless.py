# -*- coding: utf-8 -*-
"""
無頭測試：停靠幾何計算、驗證函式、狀態比對、停靠控制器行為。
    QT_QPA_PLATFORM=offscreen python -m pytest -q tests      （或）
    QT_QPA_PLATFORM=offscreen python tests/test_headless.py
"""
import os
import sys
import unittest

os.environ.setdefault("QT_QPA_PLATFORM", "offscreen")
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from PySide6.QtCore import QPoint, QRect, QSize  # noqa: E402
from PySide6.QtWidgets import QApplication  # noqa: E402

from nettool.ui_qt import edge_dock as ed  # noqa: E402
from nettool.ui_qt import validators as v  # noqa: E402
from nettool.ui_qt.backend_interface import normalize_config  # noqa: E402
from nettool.ui_qt.mock_backend import MOCK_CONFIG, MockBackend  # noqa: E402

APP = QApplication.instance() or QApplication(sys.argv)

AVAIL = QRect(0, 0, 1920, 1040)          # 主螢幕（扣掉工作列）
AVAIL2 = QRect(1920, -200, 1440, 900)     # 右側第二螢幕（不同高度 / 負座標）
FULL = QSize(388, 505)


class DockGeometryTest(unittest.TestCase):
    def test_snap_side(self):
        self.assertEqual(ed.snap_side(QRect(10, 100, 388, 505), AVAIL, 24), ed.LEFT)
        self.assertEqual(ed.snap_side(QRect(-50, 100, 388, 505), AVAIL, 24), ed.LEFT)
        self.assertEqual(ed.snap_side(QRect(1920 - 388 - 5, 100, 388, 505), AVAIL, 24), ed.RIGHT)
        self.assertEqual(ed.snap_side(QRect(1700, 100, 388, 505), AVAIL, 24), ed.RIGHT)  # 超出右緣
        self.assertEqual(ed.snap_side(QRect(600, 100, 388, 505), AVAIL, 24), ed.NONE)
        self.assertEqual(ed.snap_side(QRect(1920 + 30, 0, 388, 505), AVAIL2, 24), ed.NONE)
        self.assertEqual(ed.snap_side(QRect(1920 + 5, 0, 388, 505), AVAIL2, 24), ed.LEFT)

    def test_expanded_right(self):
        r = ed.docked_rect(ed.RIGHT, AVAIL, FULL, 500, False, 22, 176)
        self.assertEqual(r.right(), AVAIL.right())
        self.assertEqual(r.size(), FULL)
        self.assertEqual(r.center().y() // 1, 500 - 1 + (FULL.height() % 2))  # 以 center_y 為中心

    def test_collapsed_right_is_strip_at_edge(self):
        r = ed.docked_rect(ed.RIGHT, AVAIL, FULL, 500, True, 22, 176)
        self.assertEqual((r.width(), r.height()), (22, 176))
        self.assertEqual(r.right(), AVAIL.right())
        e = ed.docked_rect(ed.RIGHT, AVAIL, FULL, 500, False, 22, 176)
        self.assertLessEqual(abs(r.center().y() - e.center().y()), 1)   # 同一個垂直中心

    def test_collapsed_left(self):
        r = ed.docked_rect(ed.LEFT, AVAIL, FULL, 300, True, 22, 176)
        self.assertEqual(r.left(), AVAIL.left())
        self.assertEqual(r.width(), 22)

    def test_clamped_inside_screen(self):
        for cy in (-1000, 0, 5000):
            for c in (True, False):
                r = ed.docked_rect(ed.RIGHT, AVAIL, FULL, cy, c, 22, 176)
                self.assertTrue(AVAIL.contains(r), (cy, c, r))

    def test_second_monitor(self):
        for side in (ed.LEFT, ed.RIGHT):
            for c in (True, False):
                r = ed.docked_rect(side, AVAIL2, FULL, 0, c, 22, 176)
                self.assertTrue(AVAIL2.contains(r), (side, c, r))
        self.assertEqual(ed.docked_rect(ed.RIGHT, AVAIL2, FULL, 0, True, 22, 176).right(),
                         AVAIL2.right())
        self.assertEqual(ed.docked_rect(ed.LEFT, AVAIL2, FULL, 0, True, 22, 176).left(),
                         AVAIL2.left())

    def test_panel_offset_slides_from_edge(self):
        # 右側：panel 靠左 → 先露出左緣
        self.assertEqual(ed.panel_offset(ed.RIGHT, QSize(100, 505), FULL), QPoint(0, 0))
        # 左側：panel 靠右 → 先露出右緣
        self.assertEqual(ed.panel_offset(ed.LEFT, QSize(100, 505), FULL), QPoint(100 - 388, 0))
        # 收合高度較矮 → 垂直置中
        self.assertEqual(ed.panel_offset(ed.RIGHT, QSize(22, 176), FULL).y(), (176 - 505) // 2)
        self.assertEqual(ed.panel_offset(ed.NONE, FULL, FULL), QPoint(0, 0))

    def test_undocked_pos_moves_away_from_edge(self):
        win = QRect(1920 - 388, 200, 388, 505)
        p = ed.undocked_pos(ed.RIGHT, AVAIL, win, 40)
        self.assertEqual(p.x() + 388 - 1, AVAIL.right() - 40)
        self.assertEqual(ed.snap_side(QRect(p, FULL), AVAIL, 24), ed.NONE)


class DockControllerTest(unittest.TestCase):
    """用真正的 MainWindow + 控制器（offscreen），驗證狀態切換與幾何。"""
    @classmethod
    def setUpClass(cls):
        from nettool.ui_qt.main_window import MainWindow
        from nettool.ui_qt.theme import qss
        APP.setStyleSheet(qss())
        cls.win = MainWindow(MockBackend(apply_delay=0))
        cls.win.show()
        cls.win.refresh(sync=True)
        APP.processEvents()

    def test_dock_collapse_expand_undock(self):
        w, d = self.win, self.win.dock
        avail = d.screen().availableGeometry()
        d.dock(ed.RIGHT, collapse=False)
        APP.processEvents()
        self.assertEqual(w.geometry().right(), avail.right())
        self.assertEqual(w.width(), d.full_size.width())
        self.assertTrue(w.panel.isVisible())
        self.assertEqual(d.side, ed.RIGHT)
        self.assertEqual(w.settings["dock_side"], ed.RIGHT)     # 已寫入 app_settings

        d.collapse(); d._anim.setCurrentTime(d._anim.duration()); APP.processEvents()
        self.assertTrue(d.collapsed)
        self.assertEqual(w.width(), d.strip_width)
        self.assertEqual(w.geometry().right(), avail.right())
        self.assertTrue(w.strip.isVisible())
        self.assertFalse(w.panel.isVisible())

        d.expand(); d._anim.setCurrentTime(d._anim.duration()); APP.processEvents()
        self.assertFalse(d.collapsed)
        self.assertEqual(w.width(), d.full_size.width())
        self.assertFalse(w.strip.isVisible())

        d.undock(); APP.processEvents()
        self.assertEqual(d.side, ed.NONE)
        self.assertEqual(w.size(), d.full_size)
        self.assertEqual(w.settings["dock_side"], ed.NONE)

    def test_no_collapse_while_busy(self):
        w, d = self.win, self.win.dock
        d.dock(ed.LEFT, collapse=False)
        w._busy = True
        self.assertTrue(d.is_blocked())
        d._try_collapse()
        self.assertFalse(d.collapsed)
        w._busy = False
        self.assertFalse(d.is_blocked())
        d.undock()

    def test_drag_to_edge_snaps(self):
        w, d = self.win, self.win.dock
        avail = d.screen().availableGeometry()
        w.move(avail.center() - w.rect().center())
        start = w.geometry().center()
        d.drag_begin(start)
        target_x = avail.right() - w.width() // 2 - 5       # 拖到距右緣 ~5px
        d.drag_move(QPoint(target_x, start.y()))
        d.drag_end(QPoint(target_x, start.y()))
        self.assertEqual(d.side, ed.RIGHT)
        self.assertEqual(w.geometry().right(), avail.right())
        # 往內拖 → 解除停靠
        g = w.geometry().center()
        d.drag_begin(g)
        d.drag_move(QPoint(g.x() - 200, g.y()))
        d.drag_end(QPoint(g.x() - 200, g.y()))
        self.assertEqual(d.side, ed.NONE)


class ValidatorTest(unittest.TestCase):
    def test_ipv4(self):
        for ok in ("0.0.0.0", "192.168.1.100", "255.255.255.255", "10.0.10.1"):
            self.assertTrue(v.is_ipv4(ok), ok)
        for bad in ("", "1.2.3", "256.1.1.1", "192.168.1.300", "01.2.3.4", "1.2.3.4.5", "a.b.c.d", " 1.2.3.4x"):
            self.assertFalse(v.is_ipv4(bad), bad)

    def test_mask(self):
        self.assertEqual(v.mask_to_prefix("255.255.255.0"), 24)
        self.assertEqual(v.mask_to_prefix("255.255.252.0"), 22)
        self.assertIsNone(v.mask_to_prefix("255.0.255.0"))
        self.assertEqual(v.prefix_to_mask(20), "255.255.240.0")
        self.assertEqual(v.normalize_mask("/24"), "255.255.255.0")
        self.assertEqual(v.normalize_mask("16"), "255.255.0.0")
        self.assertEqual(v.normalize_mask("255.255.255.0  (/24)"), "255.255.255.0")
        self.assertIsNone(v.normalize_mask("255.255.0.255"))
        self.assertIsNone(v.normalize_mask("/33"))

    def test_vlan(self):
        for ok in ("", "0", "1", "4094", 10, None):
            self.assertIsNone(v.validate_vlan(ok), ok)
        for bad in ("4095", "-1", "abc", "99999"):
            self.assertIsNotNone(v.validate_vlan(bad), bad)

    def test_profile(self):
        p = dict(MOCK_CONFIG["profiles"][0])
        self.assertEqual(v.validate_profile(p), {})
        p["ip_address"] = "192.168.1.300"
        p["vlan_id"] = "5000"
        p["dns_secondary"] = "1.1.1"
        errs = v.validate_profile(p)
        self.assertEqual(set(errs), {"ip_address", "vlan_id", "dns_secondary"})
        # DHCP 時不檢查 IP 欄位
        p2 = dict(p, dhcp_enabled=True, vlan_id=0, dns_secondary="")
        self.assertEqual(v.validate_profile(p2), {})
        self.assertIn("name", v.validate_profile(dict(p2, name="  ")))


class DetectTest(unittest.TestCase):
    def test_detect_matches_profile2(self):
        be = MockBackend(apply_delay=0)
        cfg = be.load_config()
        st = be.get_status("區域連線 2")
        self.assertEqual(be.detect_active_profile(st, cfg["profiles"], 2), 2)
        st["vlan_id"] = 0
        self.assertEqual(be.detect_active_profile(st, cfg["profiles"]), 3)   # DHCP + VLAN 0
        st["dhcp_enabled"] = False
        self.assertIsNone(be.detect_active_profile(st, cfg["profiles"]))

    def test_apply_then_detect(self):
        be = MockBackend(apply_delay=0)
        cfg = be.load_config()
        be.apply_profile(cfg["profiles"][3])
        st = be.get_status("區域連線 2")
        self.assertEqual(be.detect_active_profile(st, cfg["profiles"]), 4)

    def test_normalize_keeps_keys(self):
        cfg = normalize_config({"app_settings": {"always_on_top": True, "custom": 1},
                                "profiles": [{"id": 1, "name": "A", "vlan_id": "7"}]})
        self.assertEqual(len(cfg["profiles"]), 6)
        self.assertEqual(cfg["profiles"][0]["vlan_id"], 7)
        self.assertEqual(cfg["app_settings"]["custom"], 1)
        self.assertEqual(cfg["app_settings"]["dock_side"], "none")


# =============================================================================
# 網路工具
# =============================================================================
class HostPortValidatorTest(unittest.TestCase):
    def test_validate_host(self):
        for ok in ("192.168.1.1", "8.8.8.8", "google.com", "nas.local", "my-host", "a.b-c.d"):
            self.assertIsNone(v.validate_host(ok), ok)
        for bad in ("", "  ", "192.168.1.300", "1.2.3", "bad host", "-abc.com", "abc-.com",
                    "a..b", "例子.com", "x" * 64 + ".com"):
            self.assertIsNotNone(v.validate_host(bad), bad)

    def test_parse_ports(self):
        self.assertEqual(v.parse_ports("22,80,443"), [22, 80, 443])
        self.assertEqual(v.parse_ports(" 443, 22 ,22，80 "), [22, 80, 443])     # 去重、全形逗號
        self.assertEqual(v.parse_ports("8000-8003"), [8000, 8001, 8002, 8003])
        self.assertEqual(v.parse_ports("22 80;8080~8081"), [22, 80, 8080, 8081])
        self.assertEqual(len(v.parse_ports("1-65535")), 65535)
        for bad in ("", "0", "65536", "80-22", "abc", "22,,x", "1-2-3", "-5"):
            with self.assertRaises(ValueError, msg=bad):
                v.parse_ports(bad)
        self.assertIsNone(v.validate_ports("1-1024"))
        self.assertIn("起始值", v.validate_ports("100-10"))


class ParserTest(unittest.TestCase):
    def test_ping_parse_en_zh(self):
        from nettool.ui_qt.net_tools import parse_ping_output as pp
        en = ("\r\nPinging 192.168.50.1 with 32 bytes of data:\r\n"
              "Reply from 192.168.50.1: bytes=32 time<1ms TTL=64\r\n\r\nPing statistics ...")
        zh = ("\r\nPing 8.8.8.8 (使用 32 位元組的資料):\r\n"
              "回覆自 8.8.8.8: 位元組=32 時間=13ms TTL=117\r\n\r\n8.8.8.8 的 Ping 統計資料:")
        e = pp(en, 1, "192.168.50.1")
        self.assertEqual((e["type"], e["time_ms"], e["ttl"], e["bytes"]), ("reply", 0.0, 64, 32))
        z = pp(zh, 2, "8.8.8.8")
        self.assertEqual((z["type"], z["time_ms"], z["ttl"], z["ip"]), ("reply", 13.0, 117, "8.8.8.8"))
        self.assertEqual(pp("Pinging x:\r\nRequest timed out.\r\n", 3, "x")["type"], "timeout")
        self.assertEqual(pp("Ping x:\r\n要求等候逾時。\r\n", 3, "x")["type"], "timeout")
        un = pp("Pinging 10.0.0.9 with 32 bytes of data:\r\n"
                "Reply from 10.0.0.5: Destination host unreachable.\r\n", 4, "10.0.0.9")
        self.assertEqual(un["type"], "error")
        self.assertIn("unreachable", un["message"])

    def test_tracert_parse(self):
        from nettool.ui_qt.net_tools import parse_tracert_line as pt
        h = pt("  1    <1 ms    <1 ms    <1 ms  192.168.50.1")
        self.assertEqual((h["hop"], h["rtts"], h["ip"], h["host"]), (1, [0.0, 0.0, 0.0], "192.168.50.1", ""))
        h = pt("  4     4 ms     4 ms     5 ms  tpdb-3301.hinet.net [168.95.229.42]")
        self.assertEqual((h["rtts"], h["ip"], h["host"]), ([4.0, 4.0, 5.0], "168.95.229.42", "tpdb-3301.hinet.net"))
        h = pt("  3     *        *        *     Request timed out.")
        self.assertEqual((h["rtts"], h["ip"]), ([None, None, None], ""))
        h = pt("  3     *        *        *     要求等候逾時。")
        self.assertEqual(h["ip"], "")
        h = pt(" 12    15 ms     *       14 ms  72.14.202.18")
        self.assertEqual(h["rtts"], [15.0, None, 14.0])
        for junk in ("", "Tracing route to google.com [142.251.42.238]",
                     "over a maximum of 30 hops:", "Trace complete.", "追蹤完成。"):
            self.assertIsNone(pt(junk), junk)


class TcpScanTest(unittest.TestCase):
    def test_scan_localhost(self):
        """真的 socket 掃描 127.0.0.1：一個監聽中的 port 必須是 open。"""
        import socket
        import threading
        from nettool.ui_qt.net_tools import tcp_scan
        srv = socket.socket(); srv.bind(("127.0.0.1", 0)); srv.listen(8)
        port = srv.getsockname()[1]
        free = socket.socket(); free.bind(("127.0.0.1", 0)); closed_port = free.getsockname()[1]; free.close()
        evs = []
        tcp_scan("127.0.0.1", [port, closed_port], 300, 10, threading.Event(), evs.append)
        srv.close()
        st = {e["port"]: e["state"] for e in evs if e["type"] == "port"}
        self.assertEqual(st[port], "open")
        # 有的主機會回 RST（closed）；防火牆丟棄 SYN 時則是逾時（filtered）。兩者都不是開放。
        self.assertIn(st[closed_port], ("closed", "filtered"))
        self.assertEqual(evs[0]["type"], "start")


class TncParseTest(unittest.TestCase):
    def test_port_state_and_source_ip(self):
        from nettool.ui_qt.backend_interface import BackendError
        from nettool.ui_qt.net_tools import (
            _as_str_list, _ipv4_or_blank, _json_payload, _tnc_script, tnc_port_state,
        )
        self.assertEqual(tnc_port_state(True), "open")
        self.assertEqual(tnc_port_state(False), "closed")
        self.assertEqual(tnc_port_state(None), "filtered")
        body = (
            "noise\n___NETTOOL_JSON_BEGIN___\n"
            '{"kind":"route","source":"MSFT_NetIPAddress (Name = \\";?A8\\")","hops":"127.0.0.1"}\n'
            "___NETTOOL_JSON_END___\n"
        )
        data = _json_payload(body)
        self.assertEqual(_as_str_list(data["hops"]), ["127.0.0.1"])
        self.assertEqual(_ipv4_or_blank(data["source"]), "")
        self.assertEqual(_ipv4_or_blank("127.0.0.1"), "127.0.0.1")
        self.assertEqual(_as_str_list(["8.8.8.8", " "]), ["8.8.8.8"])
        script = _tnc_script("localhost", None)
        self.assertIn("ConvertTo-NettoolIPv4", script)
        self.assertIn("-TraceRoute", script)
        self.assertNotIn("[string]$r.SourceAddress", script)
        port_script = _tnc_script("127.0.0.1", 445)
        self.assertIn("-Port 445", port_script)
        self.assertIn("TcpTestSucceeded", port_script)
        err = (
            "___NETTOOL_JSON_BEGIN___\n"
            '{"kind":"error","message":"bad host"}\n'
            "___NETTOOL_JSON_END___\n"
        )
        with self.assertRaises(BackendError):
            _json_payload(err)


class ToolRunTest(unittest.TestCase):
    """mock ping 在背景執行不會卡住 UI，按停止會立即停。"""
    @classmethod
    def setUpClass(cls):
        from nettool.ui_qt.backend_interface import normalize_config
        from nettool.ui_qt.pages import PingPage, ScanPage
        from nettool.ui_qt.pages.base import ToolContext
        from nettool.ui_qt.theme import qss
        APP.setStyleSheet(qss())
        cls.be = MockBackend(apply_delay=0, tool_speed=1.0)       # 接近真實節奏（每秒 1 筆）
        cls.settings = normalize_config({})["app_settings"]
        cls.saves = []
        cls.ctx = ToolContext(cls.be, cls.settings, lambda: {"gateway": "192.168.50.1"},
                              lambda: cls.saves.append(1))
        cls.Ping, cls.Scan = PingPage, ScanPage

    def _pump(self, sec):
        import time
        end = time.monotonic() + sec
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def test_ping_start_stop(self):
        import time
        pg = self.Ping(self.ctx)
        pg.ed_target.setText("192.168.50.1")
        pg.cb_cont.setChecked(True)                  # 連續模式：不按停止就不會結束
        t0 = time.monotonic()
        pg.start()
        self.assertLess(time.monotonic() - t0, 0.2, "start() 不可阻塞 UI")
        self.assertTrue(pg.running)
        self.assertEqual(pg.btn_run.text(), "停止")
        self.assertFalse(pg.ed_target.isEnabled())
        self._pump(1.3)
        self.assertGreaterEqual(pg.sent, 1)
        run = pg._run
        t1 = time.monotonic()
        pg.stop()
        self.assertLess(time.monotonic() - t1, 0.1, "stop() 必須立即返回")
        self.assertFalse(pg.running)
        self.assertEqual(pg.btn_run.text(), "開始")
        run.thread.join(0.5)
        self.assertFalse(run.thread.is_alive(), "背景執行緒應在取消後立即結束")
        sent = pg.sent
        self._pump(1.2)
        self.assertEqual(pg.sent, sent, "停止後不應再有新結果")
        self.assertIn("傳送", pg.log.toPlainText())
        self.assertEqual(self.settings["tools"]["ping"]["target"], "192.168.50.1")
        self.assertIn("192.168.50.1", self.settings["tools"]["recent_targets"])

    def test_ping_invalid_target(self):
        pg = self.Ping(self.ctx)
        pg.ed_target.setText("192.168.1.300")
        pg.start()
        self.assertFalse(pg.running)
        self.assertTrue(pg.ed_target.property("error"))

    def test_ping_range_blocks_cross_subnet_and_over_255(self):
        pg = self.Ping(self.ctx)
        for bad in ("192.168.0.0/23", "192.168.1.1-192.168.2.10", "192.168.1.0-255"):
            pg.ed_target.setText(bad)
            pg.start()
            self.assertFalse(pg.running, bad)
            self.assertTrue(pg.ed_target.property("error"), bad)

    def test_ping_range_sweep_displays_arp_vendor_and_can_stop(self):
        from nettool.ui_qt.pages.base import ToolContext
        be = MockBackend(apply_delay=0, tool_speed=0)
        ctx = ToolContext(be, self.settings, lambda: {"ip_address": "192.168.50.250"}, lambda: None)
        pg = self.Ping(ctx)
        pg.ed_target.setText("192.168.50.1-254")
        self.assertFalse(pg.lbl_range_hint.isHidden())
        pg.start()
        self._pump(0.6)
        self.assertFalse(pg.running)
        self.assertEqual(pg.scanned, 254)
        self.assertEqual(pg.online_count, 6)
        self.assertGreaterEqual(pg.arp_only_count, 2)
        text = pg.log.toPlainText()
        self.assertIn("[在線 - ICMP]", text)
        self.assertIn("[在線 - 僅ARP]", text)
        self.assertIn("C0-56-E3-11-22-33 (Hikvision)", text)
        self.assertIn("DA-12-34-56-78-9A (隨機MAC/虛擬網卡)", text)
        self.assertNotIn("192.168.50.2 ", text)  # 離線 IP 不應列出

        # 中途可中斷掃描
        slow_ctx = ToolContext(MockBackend(apply_delay=0, tool_speed=2.0), self.settings, lambda: {}, lambda: None)
        pg2 = self.Ping(slow_ctx)
        pg2.ed_target.setText("192.168.50.0/24")
        pg2.start()
        self._pump(0.15)
        self.assertTrue(pg2.running)
        pg2.stop()
        self.assertFalse(pg2.running)
        self.assertLess(pg2.scanned, 254)

    def test_bad_hostname_reports_error(self):
        pg = self.Ping(self.ctx)
        pg.ed_target.setText("nohost.invalid")
        pg.start()
        self._pump(0.4)
        self.assertFalse(pg.running)
        self.assertIn("無法解析", pg.log.toPlainText())

    def test_scan_progress_and_stop(self):
        sc = self.Scan(self.ctx)
        sc.ed_target.setText("192.168.50.20")
        sc.cb_preset.setCurrentIndex(sc.cb_preset.findData("well"))     # 1-1024
        sc.sp_conc.setValue(50)
        sc.start()
        self._pump(0.5)
        done = len(sc.results)
        self.assertGreater(done, 0)
        self.assertLess(done, 1024)
        sc.stop()
        self.assertFalse(sc.running)
        n = len(sc.results)
        self._pump(0.4)
        self.assertEqual(len(sc.results), n)

    def test_scan_completes_and_lists_open(self):
        be = MockBackend(apply_delay=0, tool_speed=0)
        from nettool.ui_qt.pages.base import ToolContext
        ctx = ToolContext(be, self.settings, lambda: {}, lambda: None)
        sc = self.Scan(ctx)
        sc.ed_target.setText("192.168.50.20")
        sc.cb_preset.setCurrentIndex(sc.cb_preset.findData("common"))
        sc.start()
        self._pump(0.6)
        self.assertFalse(sc.running)
        text = sc.log.toPlainText()
        for port in ("22", "80", "443"):
            self.assertIn(f"{port}/tcp", text)
        self.assertNotIn("關閉", text.split("──")[0])        # 預設只列開放

    def test_scan_tnc_shows_handshake_dns_and_route(self):
        from nettool.ui_qt.mock_backend import MockBackend
        from nettool.ui_qt.pages.base import ToolContext
        be = MockBackend(apply_delay=0, tool_speed=0)
        ctx = ToolContext(be, self.settings, lambda: {}, lambda: None)
        sc = self.Scan(ctx)
        sc.ed_target.setText("192.168.50.20")
        sc.cb_preset.setCurrentIndex(sc.cb_preset.findData("common"))
        sc.cb_tnc.setChecked(True)
        self.assertFalse(sc.sp_conc.isEnabled())
        sc.start()
        self._pump(0.8)
        self.assertFalse(sc.running)
        detail = sc.detail.toPlainText()
        self.assertFalse(sc.detail.isHidden())
        self.assertIn("三次握手", detail)
        self.assertIn("Test-NetConnection", detail)
        self.assertIn("DNS", detail)
        self.assertIn("192.168.50.20", detail)
        self.assertIn("路由", detail)
        self.assertIn("來源", detail)
        self.assertIn("192.168.50.250", detail)
        text = sc.log.toPlainText()
        self.assertIn("在聽", text)
        self.assertIn("三次握手成功", text)
        self.assertIn("未聽", text)
        sc.cb_tnc.setChecked(False)
        self.assertTrue(sc.sp_conc.isEnabled())


class DockBlockedByToolTest(unittest.TestCase):
    def test_tool_running_blocks_collapse(self):
        from nettool import __version__
        from nettool.ui_qt import APP_VERSION
        from nettool.ui_qt.main_window import MainWindow

        import nettool_core

        self.assertEqual(__version__, "4.10")
        self.assertEqual(APP_VERSION, "4.10")
        self.assertEqual(nettool_core.core_version(), "4.1.0")
        win = MainWindow(MockBackend(apply_delay=0, tool_speed=1.0))
        self.assertEqual(win.version, "4.10")
        win.show(); win.refresh(sync=True)
        APP.processEvents()
        # 驗證警告列顯示時，狀態卡各列文字高度不被壓縮裁切
        for w in (win.lbl_nic, win.val_ip, win.val_gw, win.val_dns1, win.val_vlan):
            self.assertGreaterEqual(w.height(), 20, f"{w.text()} 高度不足遭裁切")
        self.assertLessEqual(win.val_ip.geometry().bottom(), win.val_gw.geometry().top() + 1)

        win.dock.dock(ed.RIGHT, collapse=False)
        pg = win.tool_pages[0]
        win.set_tab(2, save=False)
        pg.ed_target.setText("192.168.50.1"); pg.cb_cont.setChecked(True)
        pg.start()
        self.assertTrue(win.dock.is_blocked())
        win.dock._try_collapse()
        self.assertFalse(win.dock.collapsed)
        self.assertTrue(win.nav.btns[2].running)
        pg.stop()
        self.assertFalse(win.dock.is_blocked())
        self.assertFalse(win.nav.btns[2].running)
        win.dock.undock()
        # Ctrl+Tab 類的切換（5 個分頁：0 切換 / 1 手動設定 / 2 Ping / 3 Tracert / 4 Port 掃描）
        win.set_tab(0, save=False); win.step_tab(1); self.assertEqual(win.stack.currentIndex(), 1)
        win.step_tab(-2); self.assertEqual(win.stack.currentIndex(), 4)
        win.close()


class ManualPageTest(unittest.TestCase):
    def _pump(self, sec):
        import time
        end = time.monotonic() + sec
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def test_manual_page_sync_validate_and_apply(self):
        from nettool.ui_qt.main_window import MainWindow
        from nettool.ui_qt.theme import qss

        APP.setStyleSheet(qss())
        be = MockBackend(apply_delay=0)
        win = MainWindow(be)
        win.show()
        win.refresh(sync=True)
        APP.processEvents()

        win.set_tab(1, save=False)
        mp = win.manual_page
        self.assertEqual(mp.selected_adapter(), "區域連線 2")
        self.assertTrue(mp.rb_dhcp.isChecked())

        # 切換固定 IP 並測試無效設定會被攔截
        mp.rb_static.setChecked(True)
        mp.ed_ip.setText("0.0.0.0")
        mp.cb_mask.setEditText("255.255.255.0")
        mp.rb_dns_static.setChecked(True)
        mp.ed_dns1.setText("")
        mp.ed_dns2.setText("1.1.1.1")
        mp.apply_now()
        self.assertFalse(mp.busy)
        self.assertTrue(mp.fields["ip_address"].err.isVisible())
        self.assertTrue(mp.fields["dns_primary"].err.isVisible())

        # 填入合法固定 IP 與 DNS 並套用
        mp.ed_ip.setText("192.168.88.50")
        mp.cb_mask.setEditText("/24")
        mp.ed_gw.setText("192.168.88.1")
        mp.ed_vlan.setText("0")
        mp.ed_dns1.setText("8.8.8.8")
        mp.ed_dns2.setText("1.1.1.1")
        mp.apply_now()
        self._pump(0.4)
        self.assertFalse(mp.busy)
        st = be.get_status("區域連線 2")
        self.assertFalse(st["dhcp_enabled"])
        self.assertEqual(st["ip_address"], "192.168.88.50")
        self.assertEqual(st["gateway"], "192.168.88.1")
        self.assertEqual(st["dns_primary"], "8.8.8.8")
        self.assertEqual(st["dns_secondary"], "1.1.1.1")
        win.close()

    def test_auto_refresh_toggle_and_diff_detection(self):
        from nettool.ui_qt.main_window import MainWindow

        be = MockBackend(apply_delay=0)
        win = MainWindow(be)
        win.show()
        win.refresh(sync=True)
        APP.processEvents()

        # 預設啟用自動刷新
        self.assertTrue(win.settings["auto_refresh"])
        self.assertTrue(win._auto_timer.isActive())
        self.assertTrue(win.btn_auto.isChecked())

        # 狀態未變更時，auto refresh 不應觸發多餘重繪
        renders = []
        orig_render = win._render_status
        win._render_status = lambda: (renders.append(1), orig_render())
        win.refresh(sync=True, auto=True)
        self.assertEqual(renders, [])

        # 模擬外部修改網卡 IP → auto refresh 應自動偵測並更新畫面
        be._state["區域連線 2"]["ip_address"] = "192.168.50.99"
        win.refresh(sync=True, auto=True)
        self.assertEqual(len(renders), 1)
        self.assertEqual(win.status["ip_address"], "192.168.50.99")

        # 關閉自動刷新後計時器應停止
        win.set_auto_refresh(False)
        self.assertFalse(win._auto_timer.isActive())
        self.assertFalse(win.settings["auto_refresh"])
        win.close()


class IPv6AndQuickTerminalTest(unittest.TestCase):
    def _pump(self, sec: float = 0.25):
        import time
        end = time.monotonic() + sec
        while time.monotonic() < end:
            APP.processEvents()
            time.sleep(0.01)

    def test_option_c_proto_switch_and_quick_terminals(self):
        from unittest import mock
        from nettool.ui_qt import main_window as mw_mod
        from nettool.ui_qt.main_window import MainWindow
        from nettool.ui_qt.theme import PANEL_W, qss

        APP.setStyleSheet(qss())
        be = MockBackend(apply_delay=0, tool_speed=1.0)
        win = MainWindow(be)
        win.show()
        win.refresh(sync=True)
        APP.processEvents()

        # 預設 v4 模式，寬度維持精確 PANEL_W，且 CMD / PS 按鈕存在於標題列內
        self.assertEqual(win.width(), PANEL_W)
        self.assertEqual(win.proto_mode, "v4")
        self.assertEqual(win.proto_badge.text(), "IPv4")
        self.assertEqual(win.btn_cmd.text(), "CMD")
        self.assertEqual(win.btn_ps.text(), "PS")
        self.assertLessEqual(win.btn_ps.geometry().right(), PANEL_W)

        # 測試快速開啟 CMD 與 PowerShell 按鈕
        launched = []
        with mock.patch.object(mw_mod, "launch_terminal", side_effect=lambda k: launched.append(k)):
            win.btn_cmd.click()
            win.btn_ps.click()
        self.assertEqual(launched, ["cmd", "powershell"])

        # 切換至 IPv6 模式：寬度不變、跨頁同步、顯示雙堆疊 IPv6 資訊且無裁切
        win.set_proto_mode("v6", save=True)
        APP.processEvents()
        self.assertEqual(win.width(), PANEL_W)
        self.assertEqual(win.proto_badge.text(), "IPv6")
        self.assertEqual(win.settings.get("ip_view_mode"), "v6")
        self.assertEqual(win.manual_page.proto_switch.mode(), "v6")
        self.assertEqual(win.tool_pages[0].proto_switch.mode(), "v6")
        self.assertIn("2001:db8:50::250/64", win.val_ip.text())
        self.assertEqual(win.val_gw.text(), "fe80::1")
        for w in (win.lbl_nic, win.val_ip, win.val_gw, win.val_dns1, win.val_vlan):
            self.assertGreaterEqual(w.height(), 20, f"IPv6 模式列高度不足：{w.text()}")

        # 手動設定頁 IPv6 靜態驗證與套用
        win.set_tab(1, save=False)
        mp = win.manual_page
        mp.rb_v6_static.setChecked(True)
        mp.ed_ip6.setText("::1")
        mp.apply_now()
        self.assertFalse(mp.busy)
        self.assertTrue(mp.fields["ipv6_address"].err.isVisible())

        mp.ed_ip6.setText("2001:db8:88::50")
        mp.cb_prefix6.setEditText("/64")
        mp.ed_gw6.setText("fe80::1")
        mp.rb_dns6_static.setChecked(True)
        mp.ed_dns6_1.setText("2001:4860:4860::8888")
        mp.ed_dns6_2.setText("2606:4700:4700::1111")
        mp.apply_now()
        self._pump(0.35)
        st = be.get_status("區域連線 2")
        self.assertEqual(st["ipv6_address"], "2001:db8:88::50")
        self.assertEqual(st["ipv6_dns_primary"], "2001:4860:4860::8888")

        # Ping 頁 IPv6 NDP 鄰居探測（ff02::1）含離線 OUI 廠牌辨識與「連續」可勾選
        win.set_tab(2, save=False)
        pg = win.tool_pages[0]
        pg.ed_target.setText("ff02::1")
        self.assertTrue(pg.cb_cont.isEnabled(), "IPv6 ff02::1 應允許勾選連續")
        pg.cb_cont.setChecked(False)
        pg.start()
        self._pump(0.5)
        out_txt = pg.log.toPlainText()
        self.assertIn("NDP", out_txt)
        self.assertIn("Hikvision", out_txt)
        self.assertIn("Zyxel", out_txt)

        # IPv6 勾選「連續」對 ff02::1 與單一 IPv6 位址皆可啟動持續 Ping（count=0）
        pg.cb_cont.setChecked(True)
        self.assertTrue(pg.cb_cont.isEnabled())
        self.assertFalse(pg.sp_count.isEnabled())
        pg.start()
        self._pump(0.2)
        self.assertTrue(pg.running)
        self.assertEqual(pg.count, 0)
        pg.stop()
        pg.ed_target.setText("2001:db8:50::250")
        self.assertTrue(pg.cb_cont.isEnabled())

        # Ping / Tracert / Port 掃描三頁於 v6 模式的自動帶入選單皆須帶出 IPv6 IP、Link-Local、閘道與 DNS
        for idx, page in enumerate(win.tool_pages):
            page._populate_fill()
            texts = [a.text() for a in page.fill_menu.actions() if a.text()]
            joined = "\n".join(texts)
            self.assertIn("2001:db8:88::50", joined, f"分頁 {idx} 缺少目前網卡 IPv6")
            self.assertIn("fe80::a1b2:c3ff:fe4d:5e6f", joined, f"分頁 {idx} 缺少 Link-Local IPv6")
            self.assertIn("fe80::1", joined, f"分頁 {idx} 缺少 IPv6 閘道")
            self.assertIn("2001:4860:4860::8888", joined, f"分頁 {idx} 缺少主 IPv6 DNS")
            self.assertIn("2606:4700:4700::1111", joined, f"分頁 {idx} 缺少次 IPv6 DNS")
            self.assertNotIn("目前網卡 IP　", joined, f"分頁 {idx} 在 v6 模式不應混入 IPv4 項目")

        # 驗證 Tracert / Scan 內建的方案三側邊撥桿切回 v4 後同步全站並帶回 IPv4 選單
        win.tool_pages[1].proto_switch.set_mode("v4", emit=True)
        APP.processEvents()
        self.assertEqual(win.proto_mode, "v4")
        self.assertEqual(win.tool_pages[2].proto_switch.mode(), "v4")
        win.tool_pages[2]._populate_fill()
        v4_joined = "\n".join(a.text() for a in win.tool_pages[2].fill_menu.actions() if a.text())
        self.assertIn("目前網卡 IP　", v4_joined)
        win.close()

    def test_profile_dialog_ipv6_edit_and_save(self):
        from nettool.ui_qt.profile_dialog import ProfileDialog

        be = MockBackend()
        cfg = be.load_config()
        dlg = ProfileDialog(cfg["profiles"], be.list_adapters(), start_index=0, initial_proto="v6")
        self.assertEqual(dlg.proto_switch.mode(), "v6")
        dlg.rb_v6_static.setChecked(True)
        dlg.ed_ip6.setText("2001:db8:10::100")
        dlg.cb_prefix6.setEditText("/64")
        dlg.ed_gw6.setText("fe80::1")
        dlg.rb_dns6_static.setChecked(True)
        dlg.ed_dns6_1.setText("2001:4860:4860::8888")
        dlg._commit(apply=False)
        self.assertIsNotNone(dlg.result_profiles)
        p0 = dlg.result_profiles[0]
        self.assertEqual(p0["ipv6_mode"], "static")
        self.assertEqual(p0["ipv6_address"], "2001:db8:10::100")
        self.assertEqual(p0["ipv6_prefix"], 64)
        self.assertEqual(p0["ipv6_dns_primary"], "2001:4860:4860::8888")
        dlg.close()


if __name__ == "__main__":
    unittest.main(verbosity=2)
