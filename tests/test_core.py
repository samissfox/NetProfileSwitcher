# -*- coding: utf-8 -*-
"""核心模組與真實後端轉接層的離線單元測試（不需實體網卡、不改動系統設定）。"""
from __future__ import annotations

import json
import os
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from nettool import config_store, matcher, models, network, oui, validators
from nettool.ui_qt import backend_interface as bi
from nettool.ui_qt import net_tools, real_backend
from nettool.ui_qt import validators as ui_validators


def _make_profile(**overrides) -> models.Profile:
    base = {
        "id": 1,
        "name": "組別 1 - 測試",
        "adapter_name": "區域連線 2",
        "dhcp_enabled": False,
        "ip_address": "192.168.1.100",
        "subnet_mask": "255.255.255.0",
        "gateway": "192.168.1.1",
        "dns_dhcp": False,
        "dns_primary": "8.8.8.8",
        "dns_secondary": "1.1.1.1",
        "vlan_id": 0,
    }
    base.update(overrides)
    return models.Profile(**base)


def _make_snapshot(**overrides) -> models.AdapterSnapshot:
    base = {
        "name": "區域連線 2",
        "description": "Intel(R) Ethernet",
        "status": "Up",
        "mac": "00-11-22-33-44-55",
        "dhcp_enabled": False,
        "ip_address": "192.168.1.100",
        "subnet_mask": "255.255.255.0",
        "gateway": "192.168.1.1",
        "dns_dhcp": False,
        "dns_servers": ["8.8.8.8", "1.1.1.1"],
        "vlan_supported": True,
        "vlan_id": 0,
    }
    base.update(overrides)
    return models.AdapterSnapshot(**base)


class ValidatorAlignmentTest(unittest.TestCase):
    """確認核心 validators.py 與 UI ui_qt/validators.py 規則完全對齊。"""

    def _assert_same_validity(self, profile_dict: dict, expect_valid: bool, expected_keys=None):
        ui_errs = ui_validators.validate_profile(profile_dict)
        core_errs = validators.validate_profile(models.Profile.from_dict(profile_dict))
        if expect_valid:
            self.assertEqual(ui_errs, {})
            self.assertEqual(core_errs, [])
        else:
            self.assertTrue(ui_errs, f"UI 應攔截無效設定：{profile_dict}")
            self.assertTrue(core_errs, f"核心應攔截無效設定：{profile_dict}")
            self.assertEqual(len(ui_errs), len(core_errs))
            if expected_keys is not None:
                self.assertEqual(set(ui_errs.keys()), set(expected_keys))

    def test_valid_static_and_dhcp(self):
        self._assert_same_validity(_make_profile().to_dict(), expect_valid=True)
        self._assert_same_validity(
            _make_profile(dhcp_enabled=True, ip_address="", subnet_mask="", gateway="", dns_dhcp=True, dns_primary="", dns_secondary="").to_dict(),
            expect_valid=True,
        )

    def test_reserved_ip_and_gateway_same_as_ip(self):
        self._assert_same_validity(_make_profile(ip_address="0.0.0.0").to_dict(), False, {"ip_address"})
        self._assert_same_validity(_make_profile(ip_address="255.255.255.255").to_dict(), False, {"ip_address"})
        self._assert_same_validity(_make_profile(gateway="192.168.1.100").to_dict(), False, {"gateway"})
        self._assert_same_validity(_make_profile(gateway="0.0.0.0").to_dict(), False, {"gateway"})
        self._assert_same_validity(_make_profile(gateway="255.255.255.255").to_dict(), False, {"gateway"})

    def test_secondary_dns_without_primary_and_reserved_dns(self):
        self._assert_same_validity(
            _make_profile(dns_primary="", dns_secondary="1.1.1.1").to_dict(),
            False,
            {"dns_primary"},
        )
        self._assert_same_validity(
            _make_profile(dns_primary="0.0.0.0", dns_secondary="").to_dict(),
            False,
            {"dns_primary"},
        )
        self._assert_same_validity(
            _make_profile(dns_primary="8.8.8.8", dns_secondary="255.255.255.255").to_dict(),
            False,
            {"dns_secondary"},
        )

    def test_name_length_and_zero_mask(self):
        self._assert_same_validity(_make_profile(name="A" * 81).to_dict(), False, {"name"})
        self._assert_same_validity(_make_profile(subnet_mask="0.0.0.0").to_dict(), False, {"subnet_mask"})
        self._assert_same_validity(_make_profile(subnet_mask="/0").to_dict(), False, {"subnet_mask"})
        self._assert_same_validity(_make_profile(subnet_mask="/24").to_dict(), True)

    def test_mask_and_vlan_helpers(self):
        self.assertEqual(validators.canonical_mask("/24"), "255.255.255.0")
        self.assertEqual(validators.canonical_mask("255.255.255.0 (/24)"), "255.255.255.0")
        self.assertEqual(validators.normalize_mask("255.255.252.0"), "255.255.252.0")
        self.assertIsNone(validators.normalize_mask("0.0.0.0"))
        self.assertEqual(validators.parse_vlan(""), (0, None))
        self.assertEqual(validators.parse_vlan("4094"), (4094, None))
        self.assertIsNone(validators.parse_vlan("4095")[0])
        self.assertIsNotNone(validators.validate_vlan(True))


class ModelsAndConfigStoreTest(unittest.TestCase):
    def test_profile_and_app_config_roundtrip(self):
        cfg = models.default_config()
        cfg.dock_side = "right"
        cfg.dock_center_y = 500
        cfg.window_pos = [100, 200]
        cfg.last_tab = 2
        cfg.tools = {"ping": {"target": "8.8.8.8"}}
        raw = cfg.to_dict()
        restored = models.AppConfig.from_dict(raw)
        self.assertEqual(restored.to_dict(), raw)
        self.assertEqual(restored.profile_by_id(1).name, cfg.profiles[0].name)
        self.assertEqual(restored.profile_by_id(2).summary(), "10.0.10.50 | VLAN: 10")
        self.assertEqual(restored.profile_by_id(3).summary(), "DHCP 自動取得")

    def test_app_config_fills_missing_profiles(self):
        raw = {"app_settings": {"dock_side": "invalid", "last_tab": 99}, "profiles": [{"id": 1, "name": "自訂 1"}]}
        cfg = models.AppConfig.from_dict(raw)
        self.assertEqual(len(cfg.profiles), 6)
        self.assertEqual(cfg.profiles[0].name, "自訂 1")
        self.assertEqual(cfg.dock_side, "none")
        self.assertEqual(cfg.last_tab, 0)

    def test_config_store_create_idempotent_save_and_corrupt_protection(self):
        with tempfile.TemporaryDirectory() as td:
            base = Path(td)
            cfg = config_store.load_config(base)
            path = config_store.config_file(base)
            self.assertTrue(path.exists())
            self.assertEqual(len(cfg.profiles), 6)

            # 內容未變更時 save_config 不應觸發 os.replace
            with mock.patch("nettool.config_store.os.replace") as mock_replace:
                config_store.save_config(cfg, base)
                mock_replace.assert_not_called()

            # 內容變更時應寫入磁碟
            cfg.always_on_top = True
            with mock.patch("nettool.config_store.os.replace", wraps=os.replace) as mock_replace:
                config_store.save_config(cfg, base)
                mock_replace.assert_called_once()

            reloaded = config_store.load_config(base)
            self.assertTrue(reloaded.always_on_top)

            # 檔案損毀時應拋出 ConfigError 且不覆寫原檔
            path.write_text("{broken json", encoding="utf-8")
            with self.assertRaises(config_store.ConfigError):
                config_store.load_config(base)
            self.assertEqual(path.read_text(encoding="utf-8"), "{broken json")


class MatcherAndCrossAdapterTest(unittest.TestCase):
    """確認跨網卡 DHCP+VLAN 0 不會誤判、空白靜態 DNS 與不支援 VLAN 行為一致。"""

    def test_cross_adapter_dhcp_vlan0_does_not_false_match(self):
        p_eth = _make_profile(
            id=1, name="Ethernet DHCP", adapter_name="Ethernet",
            dhcp_enabled=True, ip_address="", subnet_mask="", gateway="",
            dns_dhcp=True, dns_primary="", dns_secondary="", vlan_id=0,
        )
        p_lan2 = _make_profile(
            id=2, name="區域連線 2 DHCP", adapter_name="區域連線 2",
            dhcp_enabled=True, ip_address="", subnet_mask="", gateway="",
            dns_dhcp=True, dns_primary="", dns_secondary="", vlan_id=0,
        )
        status_lan2 = {
            "adapter_name": "區域連線 2",
            "description": "Intel(R) Ethernet",
            "connected": True,
            "dhcp_enabled": True,
            "ip_address": "192.168.50.10",
            "subnet_mask": "255.255.255.0",
            "gateway": "192.168.50.1",
            "dns_dhcp": True,
            "dns_primary": "192.168.50.1",
            "dns_secondary": "",
            "vlan_id": 0,
        }
        profiles_dicts = [p_eth.to_dict(), p_lan2.to_dict()]

        # backend_interface.profile_matches 不應誤判 Ethernet 組別
        self.assertFalse(bi.profile_matches(p_eth.to_dict(), status_lan2))
        self.assertTrue(bi.profile_matches(p_lan2.to_dict(), status_lan2))

        # 即使 last_active_id == 1，也不能回傳 1（網卡不同）
        be = real_backend.NettoolBackend()
        self.assertEqual(be.detect_active_profile(status_lan2, profiles_dicts, last_active_id=1), 2)
        self.assertEqual(
            bi.NetworkBackend.detect_active_profile(be, status_lan2, profiles_dicts, last_active_id=1),
            2,
        )

        # 若該網卡完全沒有符合的組別，應回傳 None
        self.assertIsNone(be.detect_active_profile(status_lan2, [p_eth.to_dict()], last_active_id=1))

    def test_vlan_unsupported_and_empty_static_dns_consistency(self):
        p_vlan10 = _make_profile(vlan_id=10)
        p_empty_dns = _make_profile(dns_dhcp=False, dns_primary="", dns_secondary="", vlan_id=0)
        st_no_vlan = {
            "adapter_name": "區域連線 2",
            "connected": True,
            "dhcp_enabled": False,
            "ip_address": "192.168.1.100",
            "subnet_mask": "255.255.255.0",
            "gateway": "192.168.1.1",
            "dns_dhcp": True,
            "dns_primary": "",
            "dns_secondary": "",
            "vlan_id": None,
        }
        snap_no_vlan = real_backend._snapshot_from_status(st_no_vlan)

        # 網卡不支援 VLAN（None）時，不能匹配 VLAN 10，但可匹配 VLAN 0
        self.assertFalse(bi.profile_matches(p_vlan10.to_dict(), st_no_vlan))
        self.assertFalse(matcher.snapshot_matches(snap_no_vlan, p_vlan10))

        # 空白靜態 DNS 與 Windows 回報的 dns_dhcp=True 且無 DNS 清單一致
        self.assertTrue(bi.profile_matches(p_empty_dns.to_dict(), st_no_vlan))
        self.assertTrue(matcher.snapshot_matches(snap_no_vlan, p_empty_dns))

    def test_mismatch_reasons_single_pass_and_find_active_profile(self):
        p = _make_profile(ip_address="10.0.0.10", vlan_id=20)
        snap = _make_snapshot(ip_address="10.0.0.99", vlan_id=0)
        reasons = matcher.mismatch_reasons(snap, p)
        self.assertEqual(len(reasons), 2)
        self.assertTrue(any("IPv4" in r for r in reasons))
        self.assertTrue(any("VLAN" in r for r in reasons))

        p1 = _make_profile(id=1)
        p2 = _make_profile(id=2)
        ok_snap = _make_snapshot()
        self.assertEqual(matcher.mismatch_reasons(ok_snap, p1), [])
        snaps = {"區域連線 2".casefold(): ok_snap}
        self.assertEqual(matcher.find_active_profile([p1, p2], snaps, preferred_id=2).id, 2)
        self.assertEqual(matcher.find_active_profile([p1, p2], snaps, preferred_id=99).id, 1)


class NetworkEfficiencyAndErrorTest(unittest.TestCase):
    """測試 network.py 單次查詢、EncodedCommand、跳過重複設定與 DHCP 冪等處理。"""

    def test_run_powershell_uses_encoded_command_without_tempfile(self):
        fake_proc = mock.MagicMock()
        fake_proc.returncode = 0
        fake_proc.communicate.return_value = (b"ok", b"")
        with mock.patch("nettool.network.subprocess.Popen", return_value=fake_proc) as popen, \
             mock.patch("nettool.network.tempfile.mkstemp") as mkstemp:
            code, out, err = network._run_powershell("Write-Output 'ok'", timeout=5)
            self.assertEqual((code, out, err), (0, "ok", ""))
            mkstemp.assert_not_called()
            cmd = popen.call_args[0][0]
            self.assertIn("-EncodedCommand", cmd)
            self.assertIn("-OutputFormat", cmd)

    def test_list_adapters_and_read_win32_fast_path_and_ps_fallback(self):
        # 1. Win32 快速路徑命中時，完全不應呼叫 PowerShell
        adapter = models.AdapterInfo("區域連線 2", "Intel", "Up", "AA", 1, True)
        snap = _make_snapshot()
        with mock.patch("nettool.network._win32_query_all", return_value=([adapter], {"區域連線 2".casefold(): snap})), \
             mock.patch("nettool.network._run_powershell") as ps:
            adapters, got = network.list_adapters_and_read(["區域連線 2"])
            ps.assert_not_called()
            self.assertEqual([a.name for a in adapters], ["區域連線 2"])
            self.assertEqual(got, snap)

        # 2. Win32 例外時退回單次 PowerShell 查詢
        payload = json.dumps({
            "adapters": [
                {"name": "vEthernet", "description": "Virtual", "status": "Up", "mac": "AA", "if_index": 2, "hardware": False},
                {"name": "區域連線 2", "description": "Intel", "status": "Up", "mac": "BB", "if_index": 1, "hardware": True},
            ],
            "snapshot": {
                "name": "區域連線 2", "description": "Intel", "status": "Up", "mac": "BB",
                "dhcp_enabled": True, "ip_address": "192.168.50.10", "subnet_mask": "255.255.255.0",
                "gateway": "192.168.50.1", "dns_dhcp": True, "dns_servers": "192.168.50.1",
                "vlan_supported": True, "vlan_id": 0,
            },
        })
        wrapped = f"___NETTOOL_JSON_BEGIN___\n{payload}\n___NETTOOL_JSON_END___"
        with mock.patch("nettool.network._win32_query_all", side_effect=OSError("mock win32 fail")), \
             mock.patch("nettool.network._run_powershell", return_value=(0, wrapped, "")) as ps:
            adapters, snap2 = network.list_adapters_and_read(["區域連線 2"])
            ps.assert_called_once()
            self.assertEqual([a.name for a in adapters], ["區域連線 2", "vEthernet"])
            self.assertIsNotNone(snap2)
            self.assertEqual(snap2.name, "區域連線 2")
            self.assertEqual(snap2.dns_servers, ["192.168.50.1"])

    def test_adapter_not_found_marker_raises_specific_error(self):
        with mock.patch("nettool.network._win32_query_all", return_value=([], {})), \
             mock.patch("nettool.network._run_powershell", return_value=(1, "", "ADAPTER_NOT_FOUND:Ethernet")):
            with self.assertRaises(network.AdapterNotFoundError):
                network.read_adapter("Ethernet")

    def test_apply_profile_skips_redundant_commands_when_already_matching(self):
        p = _make_profile()
        before = _make_snapshot()
        with mock.patch("nettool.network.read_adapter", return_value=before) as mock_read, \
             mock.patch("nettool.network.list_adapters") as mock_list, \
             mock.patch("nettool.network.set_vlan") as mock_vlan, \
             mock.patch("nettool.network._set_ip") as mock_ip, \
             mock.patch("nettool.network._set_dns") as mock_dns, \
             mock.patch("nettool.network.time.sleep") as mock_sleep:
            res = network.apply_profile(p)
            mock_list.assert_not_called()
            mock_read.assert_called_once_with("區域連線 2")
            mock_vlan.assert_not_called()
            mock_ip.assert_not_called()
            mock_dns.assert_not_called()
            mock_sleep.assert_not_called()
            self.assertEqual(res.warnings, [])
            self.assertEqual(res.snapshot, before)

    def test_apply_profile_disabled_adapter_aborts_immediately(self):
        p = _make_profile()
        disabled = _make_snapshot(status="Disabled")
        with mock.patch("nettool.network.read_adapter", return_value=disabled), \
             mock.patch("nettool.network._set_ip") as mock_ip:
            with self.assertRaises(network.NetworkError) as ctx:
                network.apply_profile(p)
            self.assertIn("已停用", str(ctx.exception))
            mock_ip.assert_not_called()

    def test_apply_profile_vlan_unsupported_still_applies_ip_and_dns(self):
        p = _make_profile(ip_address="10.0.10.50", gateway="10.0.10.1", vlan_id=10)
        before = _make_snapshot(ip_address="192.168.1.100", vlan_supported=False, vlan_id=None)
        after = _make_snapshot(ip_address="10.0.10.50", gateway="10.0.10.1", vlan_supported=False, vlan_id=None)
        with mock.patch("nettool.network.read_adapter", side_effect=[before, after]), \
             mock.patch("nettool.network.set_vlan", side_effect=network.VlanNotSupportedError()), \
             mock.patch("nettool.network._set_ip") as mock_ip, \
             mock.patch("nettool.network._set_dns") as mock_dns, \
             mock.patch("nettool.network.time.sleep"):
            res = network.apply_profile(p)
            mock_ip.assert_called_once()
            mock_dns.assert_not_called()  # DNS 原本已一致，應跳過
            self.assertTrue(res.vlan_unsupported)
            self.assertEqual(res.warnings, [network.VLAN_UNSUPPORTED_MESSAGE])

    def test_run_netsh_ignores_dhcp_already_enabled(self):
        fake_proc = mock.MagicMock()
        fake_proc.returncode = 1
        fake_proc.stdout = "DHCP 已經在此介面上啟用。".encode(network._oem_encoding(), errors="replace")
        fake_proc.stderr = b""
        with mock.patch("nettool.network.subprocess.run", return_value=fake_proc):
            # 忽略已啟用時不應報錯
            network._run_netsh("netsh interface ipv4 set address name=\"區域連線 2\" source=dhcp", ignore_already_enabled=True)
            # 未設定忽略時應報錯
            with self.assertRaises(network.NetworkError):
                network._run_netsh("netsh interface ipv4 set address name=\"區域連線 2\" source=dhcp", ignore_already_enabled=False)

    def test_rust_win32_query_all_live_readonly(self):
        import sys
        import time

        if sys.platform != "win32":
            self.skipTest("Windows-only Win32 adapter query test")
        t0 = time.perf_counter()
        adapters, snapshots = network._win32_query_all()
        elapsed_ms = (time.perf_counter() - t0) * 1000
        self.assertGreater(len(adapters), 0)
        self.assertEqual(len(adapters), len(snapshots))
        self.assertLess(elapsed_ms, 500.0)


class RealBackendAdapterTest(unittest.TestCase):
    def test_refresh_state_and_apply_returns_status(self):
        be = real_backend.NettoolBackend()
        adapter = models.AdapterInfo("區域連線 2", "Intel", "Up", "AA", 1, True)
        snap = _make_snapshot()
        with mock.patch("nettool.ui_qt.real_backend._list_adapters_and_read", return_value=([adapter], snap)) as fn:
            adapters, status = be.refresh_state(["區域連線 2"])
            fn.assert_called_once_with(["區域連線 2"])
            self.assertEqual(adapters, [{"name": "區域連線 2", "description": "Intel", "connected": True}])
            self.assertEqual(status["adapter_name"], "區域連線 2")
            self.assertEqual(status["vlan_id"], 0)

        with mock.patch("nettool.ui_qt.real_backend._apply_profile", return_value=network.ApplyResult(snap, ["w1"])):
            res = be.apply_profile(_make_profile().to_dict())
            self.assertTrue(res["ok"])
            self.assertEqual(res["warnings"], ["w1"])
            self.assertEqual(res["status"]["ip_address"], "192.168.1.100")

        with mock.patch("nettool.ui_qt.real_backend._apply_profile", side_effect=network.NetworkError("失敗測試")):
            with self.assertRaises(bi.BackendError):
                be.apply_profile(_make_profile().to_dict())


class OuiLookupTest(unittest.TestCase):
    """離線 OUI 資料庫完整性、隨機 MAC 偵測與 oui_custom.csv 外掛優先測試。"""

    def test_required_brands_present_and_no_laa_conflict(self):
        required_vendors = {
            "Hikvision", "Dahua", "ACTi", "VIVOTEK", "Axis",
            "Hanwha/Samsung Techwin", "Uniview", "HiSharp", "LILIN", "SOYAL", "Chiyu",
            "Zyxel", "TP-Link", "D-Link", "ASUS", "Cisco", "Ubiquiti (UniFi)",
            "Aruba/HPE", "MikroTik", "Ruijie", "Tenda", "Netgear", "Huawei", "Edimax", "ZTE",
            "Synology", "QNAP", "ASUSTOR", "Dell", "Supermicro",
            "VMware", "Proxmox/QEMU", "Hyper-V",
            "Intel", "Realtek", "Broadcom", "Qualcomm", "Apple", "Samsung",
        }
        present = set(oui.BUILTIN_OUI_DB.values())
        self.assertEqual(required_vendors - present, set())
        for prefix in oui.BUILTIN_OUI_DB:
            self.assertEqual(len(prefix), 6)
            self.assertNotIn(prefix[1], {"2", "6", "A", "E"}, f"內建 OUI 不應帶 LAA 位元：{prefix}")

    def test_lookup_normalization_random_mac_and_unknown(self):
        self.assertGreater(len(oui.BUILTIN_OUI_DB), 35000)
        self.assertEqual(oui.format_mac("c0:56:e3:11:22:33"), "C0-56-E3-11-22-33")
        self.assertEqual(oui.lookup_vendor("c0:56:e3:11:22:33", custom_db={}), "Hikvision")
        self.assertEqual(oui.lookup_vendor("00-0f-fc-aa-bb-cc", custom_db={}), "LILIN")
        self.assertEqual(oui.lookup_vendor("00.13.57.01.02.03", custom_db={}), "SOYAL")
        self.assertEqual(oui.lookup_vendor("BC-24-11-01-02-03", custom_db={}), "Proxmox/QEMU")
        # 常見主機板 / 路由器前綴
        self.assertEqual(oui.lookup_vendor("30-C5-99-00-00-01", custom_db={}), "ASUS")
        self.assertEqual(oui.lookup_vendor("FC-AA-14-00-00-02", custom_db={}), "Gigabyte")
        # 隨機 MAC（第 2 碼為 2 / 6 / A / E）
        for mac in ("02-11-22-33-44-55", "16:aa:bb:cc:dd:ee", "DA-12-34-56-78-9A", "fe-00-11-22-33-44"):
            self.assertEqual(oui.lookup_vendor(mac, custom_db={}), oui.RANDOM_MAC_LABEL, mac)
        # 未知廠牌與非法字串
        self.assertEqual(oui.lookup_vendor("00-00-00-11-22-33", custom_db={}), oui.UNKNOWN_VENDOR_LABEL)
        self.assertEqual(oui.lookup_vendor("FC-FF-FF-11-22-33", custom_db={}), oui.UNKNOWN_VENDOR_LABEL)
        self.assertEqual(oui.lookup_vendor("invalid", custom_db={}), oui.UNKNOWN_VENDOR_LABEL)

    def test_custom_csv_override(self):
        with tempfile.TemporaryDirectory() as td:
            csv_path = Path(td) / "oui_custom.csv"
            csv_path.write_text(
                "\ufeff# 註解列\nOUI,Vendor\nC0-56-E3,自訂監控主機\n00:00:00,廠內設備A\n",
                encoding="utf-8",
            )
            custom = oui.load_custom_oui(csv_path)
            self.assertEqual(oui.lookup_vendor("C0-56-E3-11-22-33", custom_db=custom), "自訂監控主機")
            self.assertEqual(oui.lookup_vendor("00-00-00-22-33-44", custom_db=custom), "廠內設備A")


class PingRangeAndSweepTest(unittest.TestCase):
    """單一 C 網段解析防呆與 ICMP + ARP 混合掃描引擎測試。"""

    def test_valid_single_c_subnet_ranges(self):
        ips = ui_validators.parse_ping_range("192.168.1.1-254")
        self.assertEqual(len(ips), 254)
        self.assertEqual((ips[0], ips[-1]), ("192.168.1.1", "192.168.1.254"))

        cidr_ips = ui_validators.parse_ping_range("192.168.1.0/24")
        self.assertEqual(cidr_ips, ips)

        sub_ips = ui_validators.parse_ping_range("192.168.1.128/25")
        self.assertEqual(len(sub_ips), 126)

        full_ips = ui_validators.parse_ping_range("192.168.1.10-192.168.1.15")
        self.assertEqual(full_ips, [f"192.168.1.{i}" for i in range(10, 16)])

        self.assertEqual(len(ui_validators.parse_ping_range("192.168.1.0-254")), 255)
        # 含連字號的主機名稱不應誤判為範圍
        self.assertFalse(ui_validators.is_ping_range("my-host.local"))
        self.assertIsNone(ui_validators.validate_ping_target("my-host.local"))

    def test_invalid_cross_subnet_and_over_limit_blocked(self):
        blocked = (
            "192.168.1.1-192.168.2.10",  # 跨 C 網段
            "192.168.0.0/23",            # 跨 C 網段（512 IP）
            "10.0.0.0/16",               # 超大網段
            "192.168.1.0-255",           # 256 個 IP（超過 255 上限）
            "192.168.1.200-100",         # 起始大於結束
            "192.168.1.1-256",           # 尾段超出 255
            "192.168.1.0/33",            # 非法 CIDR
        )
        for bad in blocked:
            with self.assertRaises(ValueError, msg=bad):
                ui_validators.parse_ping_range(bad)
            self.assertIsNotNone(ui_validators.validate_ping_target(bad), bad)

    def test_probe_lan_host_hybrid_icmp_and_arp(self):
        # ICMP 正常 + ARP 有 MAC
        ev1 = net_tools.probe_lan_host(
            "192.168.1.1", 200,
            icmp_fn=lambda ip, ms: (True, 2.0, 64),
            arp_fn=lambda ip: "00-13-49-11-22-33",
        )
        self.assertTrue(ev1["online"])
        self.assertEqual(ev1["mode"], "icmp")
        self.assertEqual(ev1["mac"], "00-13-49-11-22-33")
        self.assertEqual(ev1["vendor"], "Zyxel")

        # 防火牆關閉 ICMP，但同網段 ARP 有回應 → 判定在線（僅 ARP）
        ev2 = net_tools.probe_lan_host(
            "192.168.1.64", 200,
            icmp_fn=lambda ip, ms: (False, None, None),
            arp_fn=lambda ip: "C0-56-E3-11-22-33",
        )
        self.assertTrue(ev2["online"])
        self.assertEqual(ev2["mode"], "arp_only")
        self.assertEqual(ev2["mac"], "C0-56-E3-11-22-33")
        self.assertEqual(ev2["vendor"], "Hikvision")

        # 皆無回應 → 離線
        ev3 = net_tools.probe_lan_host(
            "192.168.1.99", 200,
            icmp_fn=lambda ip, ms: (False, None, None),
            arp_fn=lambda ip: "",
        )
        self.assertFalse(ev3["online"])

    def test_windows_ping_sweep_concurrency_and_cancel(self):
        import threading

        cancel = threading.Event()
        events = []

        def fake_probe(ip, ms):
            if ip.endswith(".64"):
                return {"type": "sweep_host", "ip": ip, "online": True, "mode": "arp_only",
                        "time_ms": None, "ttl": None, "mac": "C0-56-E3-11-22-33", "vendor": "Hikvision"}
            return {"type": "sweep_host", "ip": ip, "online": False}

        ips = [f"192.168.1.{i}" for i in range(60, 70)]
        net_tools.windows_ping_sweep("192.168.1.60-69", ips, 200, 50, cancel, events.append, probe_fn=fake_probe)
        self.assertEqual(events[0]["type"], "sweep_start")
        host_evs = [e for e in events if e["type"] == "sweep_host"]
        self.assertEqual(len(host_evs), 10)
        online = [e for e in host_evs if e["online"]]
        self.assertEqual(len(online), 1)
        self.assertEqual(online[0]["vendor"], "Hikvision")

    def test_rust_ping_sweep_loopback_real_path(self):
        import sys
        import threading

        if sys.platform != "win32":
            self.skipTest("Windows-only Win32 ICMP test")
        events = []
        net_tools.windows_ping_sweep("127.0.0.1", ["127.0.0.1"], 500, 4, threading.Event(), events.append)
        self.assertEqual(events[0]["type"], "sweep_start")
        hosts = [e for e in events if e["type"] == "sweep_host"]
        self.assertEqual(len(hosts), 1)
        self.assertTrue(hosts[0]["online"])
        self.assertEqual(hosts[0]["mode"], "icmp")
        self.assertEqual(hosts[0]["ttl"], 128)


class IPv6CoreTest(unittest.TestCase):
    def test_ipv6_validators_and_parity(self):
        self.assertTrue(validators.is_ipv6("2001:db8:10::50"))
        self.assertTrue(validators.is_ipv6("fe80::1"))
        self.assertFalse(validators.is_ipv6("192.168.1.1"))
        self.assertFalse(validators.is_ipv6("2001:db8::zzzz"))
        self.assertEqual(validators.normalize_ipv6("2001:0db8:0050:0000::0250"), "2001:db8:50::250")
        self.assertEqual(validators.parse_ipv6_prefix("/64"), (64, None))
        self.assertEqual(validators.parse_ipv6_prefix("128"), (128, None))
        self.assertIsNone(validators.parse_ipv6_prefix("129")[0])
        self.assertTrue(ui_validators.is_ipv6_ndp_target("ff02::1"))
        self.assertTrue(ui_validators.is_ipv6_ndp_target("NDP"))
        self.assertFalse(ui_validators.is_ipv6_ndp_target("2001:db8::1"))
        self.assertIsNone(ui_validators.validate_ping_target("ff02::1"))
        self.assertIsNone(ui_validators.validate_ping_target("2001:4860:4860::8888"))
        self.assertIsNone(ui_validators.validate_host("2001:db8::1"))

        bad_cases = [
            {"ipv6_mode": "static", "ipv6_address": "::1", "ipv6_prefix": 64},
            {"ipv6_mode": "static", "ipv6_address": "::", "ipv6_prefix": 64},
            {"ipv6_mode": "static", "ipv6_address": "ff02::1", "ipv6_prefix": 64},
            {"ipv6_mode": "static", "ipv6_address": "2001:db8::10", "ipv6_prefix": 0},
            {"ipv6_mode": "static", "ipv6_address": "2001:db8::10", "ipv6_prefix": 64, "ipv6_gateway": "2001:db8::10"},
            {"ipv6_dns_mode": "static", "ipv6_dns_primary": "", "ipv6_dns_secondary": "2606:4700:4700::1111"},
        ]
        for extra in bad_cases:
            data = {
                "name": "IPv6 測試",
                "adapter_name": "Ethernet",
                "dhcp_enabled": True,
                "dns_dhcp": True,
                "vlan_id": 0,
                **extra,
            }
            core_errs = validators.validate_profile_dict(data)
            ui_errs = ui_validators.validate_profile(data)
            self.assertTrue(core_errs, f"預期攔截：{extra}")
            self.assertEqual(set(core_errs.keys()), set(ui_errs.keys()), f"驗證欄位不同步：{extra}")

        good = {
            "name": "雙堆疊",
            "adapter_name": "Ethernet",
            "dhcp_enabled": True,
            "dns_dhcp": True,
            "vlan_id": 0,
            "ipv6_mode": "static",
            "ipv6_address": "2001:db8:10::50",
            "ipv6_prefix": 64,
            "ipv6_gateway": "fe80::1",
            "ipv6_dns_mode": "static",
            "ipv6_dns_primary": "2001:4860:4860::8888",
            "ipv6_dns_secondary": "2606:4700:4700::1111",
        }
        self.assertEqual(validators.validate_profile_dict(good), {})
        self.assertEqual(ui_validators.validate_profile(good), {})

    def test_backward_compat_config_and_matcher_ipv6(self):
        legacy_profile = models.Profile.from_dict({
            "id": 1, "name": "舊版組別", "adapter_name": "Ethernet",
            "dhcp_enabled": False, "ip_address": "192.168.1.50", "subnet_mask": "255.255.255.0",
        })
        self.assertEqual(legacy_profile.ipv6_mode, "keep")
        self.assertEqual(legacy_profile.ipv6_dns_mode, "keep")
        self.assertEqual(legacy_profile.ipv6_prefix, 64)
        self.assertEqual(models.AppConfig.from_dict({"profiles": []}).ip_view_mode, "v4")

        snap = models.AdapterSnapshot(
            name="Ethernet", description="Test NIC", status="Up", mac="00-11-22-33-44-55",
            dhcp_enabled=False, ip_address="192.168.1.50", subnet_mask="255.255.255.0",
            gateway="", dns_dhcp=True, dns_servers=[], vlan_id=0, vlan_supported=True,
            ipv6_dhcp_enabled=False, ipv6_address="2001:db8:50::250",
            ipv6_prefix=64, ipv6_gateway="fe80::1",
            ipv6_dns_dhcp=False, ipv6_dns_servers=["2001:4860:4860::8888"],
        )
        # ipv6_mode=keep 應忽略 IPv6 差異
        self.assertTrue(matcher.snapshot_matches(snap, legacy_profile))

        # ipv6_mode=static 比對正規化後應一致
        p_v6 = _make_profile(
            id=2, name="靜態v6", adapter_name="Ethernet",
            dhcp_enabled=False, ip_address="192.168.1.50", subnet_mask="255.255.255.0",
            gateway="", dns_dhcp=True, dns_primary="", dns_secondary="", vlan_id=0,
            ipv6_mode="static", ipv6_address="2001:0db8:0050::0250",
            ipv6_prefix=64, ipv6_gateway="fe80:0::1",
            ipv6_dns_mode="static", ipv6_dns_primary="2001:4860:4860::8888",
        )
        self.assertTrue(matcher.snapshot_matches(snap, p_v6))

        p_v6_diff = _make_profile(
            id=3, name="不同v6", adapter_name="Ethernet",
            dhcp_enabled=False, ip_address="192.168.1.50", subnet_mask="255.255.255.0",
            gateway="", dns_dhcp=True, dns_primary="", dns_secondary="", vlan_id=0,
            ipv6_mode="static", ipv6_address="2001:db8:99::1", ipv6_prefix=64,
        )
        self.assertFalse(matcher.snapshot_matches(snap, p_v6_diff))
        reasons = matcher.mismatch_reasons(snap, p_v6_diff)
        self.assertTrue(any("IPv6" in r for r in reasons))

    def test_network_apply_profile_ipv6_keep_and_static(self):
        before = models.AdapterSnapshot(
            name="Ethernet", description="Test NIC", status="Up", mac="00-11-22-33-44-55",
            dhcp_enabled=True, ip_address="192.168.1.20", subnet_mask="255.255.255.0",
            gateway="", dns_dhcp=True, dns_servers=[], vlan_id=0, vlan_supported=True,
            ipv6_dhcp_enabled=True,
        )
        p_keep = _make_profile(
            id=1, name="僅v4", adapter_name="Ethernet",
            dhcp_enabled=True, dns_dhcp=True, vlan_id=0,
            ipv6_mode="keep", ipv6_dns_mode="keep",
        )
        with (
            mock.patch.object(network, "read_adapter", return_value=before),
            mock.patch.object(network, "_set_ip") as m_v4,
            mock.patch.object(network, "_set_dns") as m_dns4,
            mock.patch.object(network, "_set_ipv6") as m_v6,
            mock.patch.object(network, "_set_dns6") as m_dns6,
            mock.patch.object(network, "set_vlan", return_value=(True, "")),
            mock.patch.object(network.time, "sleep"),
        ):
            network.apply_profile(p_keep)
            m_v4.assert_not_called()
            m_dns4.assert_not_called()
            m_v6.assert_not_called()
            m_dns6.assert_not_called()

        p_static6 = _make_profile(
            id=2, name="靜態v6", adapter_name="Ethernet",
            dhcp_enabled=True, dns_dhcp=True, vlan_id=0,
            ipv6_mode="static", ipv6_address="2001:db8:10::50", ipv6_prefix=64, ipv6_gateway="fe80::1",
            ipv6_dns_mode="static", ipv6_dns_primary="2001:4860:4860::8888",
        )
        with (
            mock.patch.object(network, "read_adapter", return_value=before),
            mock.patch.object(network, "_set_ipv6") as m_v6,
            mock.patch.object(network, "_set_dns6") as m_dns6,
            mock.patch.object(network, "set_vlan", return_value=(True, "")),
            mock.patch.object(network.time, "sleep"),
        ):
            network.apply_profile(p_static6)
            m_v6.assert_called_once_with(p_static6, "Ethernet")
            m_dns6.assert_called_once_with(p_static6, "Ethernet")

    def test_ipv6_ping_and_tracert_parsers(self):
        # Windows ping -6 回應不含 bytes= 與 TTL=
        r_en = net_tools.parse_ping_output("Reply from 2001:4860:4860::8888: time=12ms", 1, "2001:4860:4860::8888")
        self.assertEqual(r_en["type"], "reply")
        self.assertEqual(r_en["time_ms"], 12.0)
        self.assertIsNone(r_en["ttl"])
        r_zh = net_tools.parse_ping_output("回覆自 fe80::1%12: 時間<1ms", 2, "fe80::1")
        self.assertEqual(r_zh["type"], "reply")
        self.assertEqual(r_zh["time_ms"], 0.0)
        self.assertIsNone(r_zh["ttl"])

        # Windows tracert -6 解析
        h1 = net_tools.parse_tracert_line("  1    <1 ms    <1 ms    <1 ms  fe80::1")
        self.assertEqual((h1["hop"], h1["ip"], h1["host"]), (1, "fe80::1", ""))
        h2 = net_tools.parse_tracert_line("  2     5 ms     4 ms     5 ms  dns.google [2001:4860:4860::8888]")
        self.assertEqual((h2["hop"], h2["ip"], h2["host"]), (2, "2001:4860:4860::8888", "dns.google"))

    def test_rust_ipv6_neighbors_query_readonly(self):
        import sys
        import nettool_core

        if sys.platform != "win32":
            self.skipTest("Windows-only Win32 NDP test")
        rows = nettool_core.query_ipv6_neighbors_win32()
        self.assertIsInstance(rows, list)
        for row in rows:
            self.assertIn("ip", row)
            self.assertIn("mac", row)
            self.assertIn("vendor", row)


if __name__ == "__main__":
    unittest.main(verbosity=2)
