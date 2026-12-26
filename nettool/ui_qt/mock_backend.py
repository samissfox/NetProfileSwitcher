# -*- coding: utf-8 -*-
"""
mock_backend.py — 假資料後端，用來預覽 / 開發 UI（不會動到任何真實網卡）。
資料與原版截圖一致：網卡「區域連線 2 — Intel(R) Ethernet Connection I217-V」。
"""
from __future__ import annotations

import copy
import hashlib
import os
import random
import tempfile
import threading
import time

from .backend_interface import BackendError, NetworkBackend, normalize_config

MOCK_ADAPTERS = [
    {"name": "區域連線 2", "description": "Intel(R) Ethernet Connection I217-V",
     "connected": True, "vlan_supported": True},
    {"name": "Wi-Fi", "description": "Intel(R) Wireless-AC 9560 160MHz",
     "connected": False, "vlan_supported": False},
    {"name": "vEthernet (Default Switch)", "description": "Hyper-V Virtual Ethernet Adapter",
     "connected": True, "vlan_supported": False},
]

ADAPTER = "區域連線 2"


def _p(pid, name, ip="", mask="", gw="", dns1="", dns2="", vlan=0, adapter=ADAPTER,
       ipv6_mode="keep", ipv6_address="", ipv6_prefix=64, ipv6_gateway="",
       ipv6_dns_mode="keep", ipv6_dns_primary="", ipv6_dns_secondary=""):
    dhcp = not ip
    return {
        "id": pid, "name": name, "adapter_name": adapter,
        "dhcp_enabled": dhcp, "ip_address": ip, "subnet_mask": mask if ip else "",
        "gateway": gw, "dns_dhcp": dhcp and not dns1,
        "dns_primary": dns1, "dns_secondary": dns2, "vlan_id": vlan,
        "ipv6_mode": ipv6_mode, "ipv6_address": ipv6_address, "ipv6_prefix": ipv6_prefix,
        "ipv6_gateway": ipv6_gateway, "ipv6_dns_mode": ipv6_dns_mode,
        "ipv6_dns_primary": ipv6_dns_primary, "ipv6_dns_secondary": ipv6_dns_secondary,
    }


MOCK_CONFIG = {
    "app_settings": {
        "always_on_top": False,
        "last_active_profile_id": 2,
        "monitored_adapter": ADAPTER,
        "dock_side": "none",
    },
    "profiles": [
        _p(1, "組別 1 - 公司內網", "192.168.1.100", "255.255.255.0", "192.168.1.1", "8.8.8.8", "1.1.1.1"),
        _p(2, "組別 2 - 設備測試網段 (VLAN 10)", vlan=10),
        _p(3, "組別 3 - 自動取得 (DHCP)"),
        _p(4, "組別 4 - 實驗室", "192.168.50.20", "255.255.255.0", "192.168.50.1", "192.168.50.1", "", 50),
        _p(5, "組別 5 - 客網", "172.16.20.30", "255.255.255.0", "172.16.20.1", "8.8.8.8", "8.8.4.4", 20),
        # 網卡名稱「Ethernet」不存在 → 主畫面黃色警告列 & 套用時錯誤視窗示範
        _p(6, "組別 6 - 隔離網段", "192.168.60.50", "255.255.255.0", "", "", "", 60, adapter="Ethernet"),
    ],
}


class MockBackend(NetworkBackend):
    def __init__(self, apply_delay: float = 2.0, config_path: str | None = None,
                 persist: bool = False, tool_speed: float = 1.0):
        self.apply_delay = apply_delay
        self.tool_speed = tool_speed      # 1.0 = 接近真實節奏；0 = 不延遲（測試 / 截圖用）
        self.persist = persist
        self.config_path = config_path or os.path.join(tempfile.gettempdir(), "nettool-ui-mock-config.json")
        self._cfg = normalize_config(copy.deepcopy(MOCK_CONFIG))
        self._lock = threading.Lock()
        self._state = {
            ADAPTER: {
                "adapter_name": ADAPTER, "description": MOCK_ADAPTERS[0]["description"],
                "connected": True, "dhcp_enabled": True,
                "ip_address": "192.168.50.250", "subnet_mask": "255.255.255.0",
                "gateway": "192.168.50.1", "dns_dhcp": True,
                "dns_primary": "192.168.50.1", "dns_secondary": "", "vlan_id": 10,
                "ipv6_dhcp_enabled": True,
                "ipv6_address": "2001:db8:50::250",
                "ipv6_link_local": "fe80::a1b2:c3ff:fe4d:5e6f",
                "ipv6_prefix": 64,
                "ipv6_gateway": "fe80::1",
                "ipv6_dns_dhcp": True,
                "ipv6_dns_primary": "2001:4860:4860::8888",
                "ipv6_dns_secondary": "",
            }
        }

    # ---- 網卡 --------------------------------------------------------------
    def list_adapters(self):
        time.sleep(0.05)
        return copy.deepcopy(MOCK_ADAPTERS)

    def get_status(self, adapter_name):
        time.sleep(0.05)
        with self._lock:
            if adapter_name in self._state:
                return copy.deepcopy(self._state[adapter_name])
        a = next((x for x in MOCK_ADAPTERS if x["name"] == adapter_name), None)
        if not a:
            raise BackendError(f"找不到網卡「{adapter_name}」。")
        return {"adapter_name": a["name"], "description": a["description"],
                "connected": a["connected"], "dhcp_enabled": True, "ip_address": "",
                "subnet_mask": "", "gateway": "", "dns_dhcp": True, "dns_primary": "",
                "dns_secondary": "", "vlan_id": None if not a["vlan_supported"] else 0}

    def apply_profile(self, profile):
        time.sleep(self.apply_delay)          # 模擬 netsh / 網卡重啟耗時
        name = profile.get("adapter_name", "")
        a = next((x for x in MOCK_ADAPTERS if x["name"] == name), None)
        if not a:
            raise BackendError(
                f"目標網卡「{name}」不存在於目前系統中。\n\n"
                "請按「編輯組別設定」將此組別的目標網卡改成實際網卡後再試一次。")
        warnings = []
        vlan = int(profile.get("vlan_id") or 0)
        if vlan and not a.get("vlan_supported"):
            warnings.append("目標網卡驅動程式不支援 VLAN ID 設定，但已成功套用 IP 與 DNS 設定。")
            vlan_val = None
        else:
            vlan_val = vlan
        if profile.get("dhcp_enabled"):
            net = f"10.0.{vlan}" if vlan else "192.168.50"
            ip, mask, gw = f"{net}.123" if vlan else f"{net}.250", "255.255.255.0", f"{net}.1"
        else:
            ip, mask, gw = profile["ip_address"], profile["subnet_mask"], profile.get("gateway", "")
        if profile.get("dns_dhcp"):
            d1, d2 = (gw or ""), ""
        else:
            d1, d2 = profile.get("dns_primary", ""), profile.get("dns_secondary", "")
        with self._lock:
            prev = copy.deepcopy(self._state.get(name, {}))
            v6_mode = (profile.get("ipv6_mode") or "keep").strip().lower()
            if v6_mode == "auto":
                v6_dhcp = True
                v6_ip = f"2001:db8:{vlan or 50}::250"
                v6_prefix = 64
                v6_gw = "fe80::1"
            elif v6_mode == "static":
                v6_dhcp = False
                v6_ip = (profile.get("ipv6_address") or "").strip()
                v6_prefix = int(profile.get("ipv6_prefix") or 64)
                v6_gw = (profile.get("ipv6_gateway") or "").strip()
            else:
                v6_dhcp = bool(prev.get("ipv6_dhcp_enabled", True))
                v6_ip = prev.get("ipv6_address", "2001:db8:50::250")
                v6_prefix = int(prev.get("ipv6_prefix") or 64)
                v6_gw = prev.get("ipv6_gateway", "fe80::1")

            v6_dns_mode = (profile.get("ipv6_dns_mode") or "keep").strip().lower()
            if v6_dns_mode == "auto":
                v6_dns_dhcp, v6_d1, v6_d2 = True, "2001:4860:4860::8888", ""
            elif v6_dns_mode == "static":
                v6_dns_dhcp = False
                v6_d1 = (profile.get("ipv6_dns_primary") or "").strip()
                v6_d2 = (profile.get("ipv6_dns_secondary") or "").strip()
            else:
                v6_dns_dhcp = bool(prev.get("ipv6_dns_dhcp", True))
                v6_d1 = prev.get("ipv6_dns_primary", "2001:4860:4860::8888")
                v6_d2 = prev.get("ipv6_dns_secondary", "")

            self._state[name] = {
                "adapter_name": name, "description": a["description"], "connected": a["connected"],
                "dhcp_enabled": bool(profile.get("dhcp_enabled")), "ip_address": ip,
                "subnet_mask": mask, "gateway": gw, "dns_dhcp": bool(profile.get("dns_dhcp")),
                "dns_primary": d1, "dns_secondary": d2, "vlan_id": vlan_val,
                "ipv6_dhcp_enabled": v6_dhcp, "ipv6_address": v6_ip,
                "ipv6_link_local": prev.get("ipv6_link_local", "fe80::a1b2:c3ff:fe4d:5e6f"),
                "ipv6_prefix": v6_prefix, "ipv6_gateway": v6_gw,
                "ipv6_dns_dhcp": v6_dns_dhcp, "ipv6_dns_primary": v6_d1, "ipv6_dns_secondary": v6_d2,
            }
        return {"ok": True, "warnings": warnings}

    # ---- 設定檔（預設只存在記憶體，persist=True 才寫檔）-------------------
    def load_config(self):
        return copy.deepcopy(self._cfg)

    def save_config(self, cfg):
        self._cfg = normalize_config(cfg)
        if self.persist:
            super().save_config(self._cfg)


    # ---- 網路工具（假資料，分段延遲，可取消）----------------------------------
    def _wait(self, cancel, sec) -> bool:
        """等待 sec*tool_speed 秒；被取消回傳 True。"""
        d = sec * self.tool_speed
        return cancel.wait(d) if d > 0 else cancel.is_set()

    def ping(self, target, count, timeout_ms, cancel, emit, family="auto"):
        ip = _fake_resolve(target, family=family)
        emit({"type": "start", "target": target, "ip": ip, "bytes": 32})
        kind = _kind(ip)
        is_v6 = ":" in ip
        seq = 0
        while not cancel.is_set() and (count <= 0 or seq < count):
            seq += 1
            rnd = random.Random(f"{ip}-{seq}")
            if kind == "dead" or (kind == "wan" and seq % 7 == 3):
                if self._wait(cancel, timeout_ms / 1000):
                    return
                emit({"type": "timeout", "seq": seq, "message": "要求等候逾時"})
                continue
            if kind == "lan":
                t, ttl = rnd.choice([0.0, 0.0, 1.0, 1.0, 2.0]), (None if is_v6 else 64)
            else:
                t, ttl = float(rnd.randint(8, 15)), (None if is_v6 else 117)
            emit({"type": "reply", "seq": seq, "ip": ip, "bytes": 32, "time_ms": t, "ttl": ttl})
            if (count <= 0 or seq < count) and self._wait(cancel, 1.0):
                return

    def ping_ndp(self, target, timeout_ms, cancel, emit):
        from nettool.oui import format_mac, lookup_vendor

        mock_neighbors = [
            ("fe80::1", "icmp6", 0.0, "00-13-49-10-20-01"),
            ("2001:db8:50::20", "icmp6", 1.0, "00-11-32-AA-BB-20"),
            ("fe80::c056:e3ff:fe11:2233", "ndp_only", None, "C0-56-E3-11-22-33"),
            ("fe80::d812:34ff:fe56:789a", "ndp_only", None, "DA-12-34-56-78-9A"),
            ("2001:db8:50::250", "icmp6", 0.0, "FC-AA-14-00-00-02"),
        ]
        emit({
            "type": "ndp_start",
            "target": target or "ff02::1",
            "total": len(mock_neighbors),
            "timeout_ms": int(timeout_ms or 500),
        })
        for ip6, mode, rtt, raw_mac in mock_neighbors:
            if cancel.is_set() or self._wait(cancel, 0.05):
                return
            mac = format_mac(raw_mac)
            emit({
                "type": "sweep_host",
                "ip": ip6,
                "online": True,
                "mode": mode,
                "time_ms": rtt,
                "ttl": None,
                "mac": mac,
                "vendor": lookup_vendor(mac),
            })

    def ping_sweep(self, target, ips, timeout_ms, concurrency, cancel, emit):
        from nettool.oui import format_mac, lookup_vendor

        emit({
            "type": "sweep_start",
            "target": target,
            "total": len(ips),
            "timeout_ms": int(timeout_ms or 200),
            "concurrency": int(concurrency or 50),
        })
        # 預設模擬幾台常見工程設備（含 ICMP 正常與僅 ARP 回應、各廠牌與隨機 MAC）
        mock_hosts = {
            1: ("icmp", 0.0, 64, "00-13-49-10-20-01"),       # Zyxel
            20: ("icmp", 1.0, 64, "00-11-32-AA-BB-20"),      # Synology
            64: ("arp_only", None, None, "C0-56-E3-11-22-33"),  # Hikvision (僅 ARP)
            100: ("arp_only", None, None, "DA-12-34-56-78-9A"),  # 隨機MAC/虛擬網卡 (僅 ARP)
            120: ("icmp", 2.0, 128, "00-0F-FC-44-55-66"),    # LILIN
            250: ("icmp", 0.0, 128, "FC-AA-14-00-00-02"),    # Gigabyte PC
        }
        step = max(1, min(int(concurrency or 50), 50))
        for i in range(0, len(ips), step):
            if cancel.is_set():
                return
            if self._wait(cancel, 0.05):
                return
            for ip in ips[i:i + step]:
                if cancel.is_set():
                    return
                last = int(ip.rsplit(".", 1)[-1])
                hit = mock_hosts.get(last)
                if hit:
                    mode, rtt, ttl, raw_mac = hit
                    mac = format_mac(raw_mac)
                    emit({
                        "type": "sweep_host",
                        "ip": ip,
                        "online": True,
                        "mode": mode,
                        "time_ms": rtt,
                        "ttl": ttl,
                        "mac": mac,
                        "vendor": lookup_vendor(mac),
                    })
                else:
                    emit({"type": "sweep_host", "ip": ip, "online": False})

    def tracert(self, target, max_hops, timeout_ms, resolve, cancel, emit, family="auto"):
        ip = _fake_resolve(target, family=family)
        emit({"type": "start", "target": target, "ip": ip, "max_hops": max_hops})
        kind = _kind(ip)
        if kind == "lan":
            route = [(ip, "", (0.0, 0.0, 0.0))]
        else:
            route = list(WAN_ROUTE)
            if kind == "dead":
                route = route[:2]
            else:
                route.append((ip, FINAL_HOST.get(ip, target if not _is_ip(target) else ""),
                              (9.0, 8.0, 9.0)))
        hop = 0
        for hop, (hip, host, rtts) in enumerate(route, 1):
            if hop > max_hops:
                break
            if self._wait(cancel, 0.9 if hip is None else 0.35):
                return
            emit({"type": "hop", "hop": hop, "rtts": list(rtts) if hip else [None] * 3,
                  "ip": hip or "", "host": host if (resolve and hip) else ""})
        if kind == "dead":
            for hop in range(hop + 1, max_hops + 1):
                if self._wait(cancel, 0.9):
                    return
                emit({"type": "hop", "hop": hop, "rtts": [None] * 3, "ip": "", "host": ""})
        emit({"type": "done", "reached": kind != "dead" and len(route) <= max_hops})

    def scan_ports(self, target, ports, timeout_ms, concurrency, cancel, emit, mode="connect", family="auto"):
        from .net_tools import service_name
        ip = _fake_resolve(target, family=family)
        emit({"type": "start", "target": target, "ip": ip, "total": len(ports), "mode": mode})
        if mode == "tnc":
            emit({"type": "dns", "name": target, "ip": ip, "addresses": [ip], "succeeded": True})
            hops = [ip] if ip.startswith("127.") or ip.startswith("192.168.") else ["192.168.50.1", ip]
            emit({"type": "route", "hops": hops, "ping": True,
                  "source": "192.168.50.250", "interface": "區域連線 2"})
        kind = _kind(ip)
        if kind == "dead":
            open_set, filt = set(), set(ports)
        elif ip.endswith(".1"):
            open_set, filt = {53, 80, 443, 8080}, {23, 445}
        elif kind == "wan":
            open_set, filt = {80, 443}, set(ports) - {80, 443}
        else:
            open_set, filt = {22, 80, 443, 502, 3389, 8080}, {23, 135, 445}
        step = max(1, int(concurrency))
        for i in range(0, len(ports), step):
            chunk = ports[i:i + step]
            slow = any(p in filt for p in chunk)
            if self._wait(cancel, (timeout_ms / 1000) if slow else 0.06):
                return
            for p in chunk:
                st = "open" if p in open_set else ("filtered" if p in filt else "closed")
                event = {"type": "port", "port": p, "state": st,
                         "ms": float(timeout_ms) if st == "filtered" else round(random.uniform(0.4, 3), 1),
                         "service": service_name(p)}
                if mode == "tnc":
                    event["handshake"] = True
                    event["listen"] = st == "open"
                emit(event)

    def restore_dhcp(self, adapter_name):
        return self.apply_profile({
            "id": 0,
            "name": "恢復 DHCP",
            "adapter_name": adapter_name,
            "dhcp_enabled": True,
            "ip_address": "",
            "subnet_mask": "",
            "gateway": "",
            "dns_dhcp": True,
            "dns_primary": "",
            "dns_secondary": "",
            "vlan_id": 0,
        })


FAKE_DNS = {"google.com": "142.251.42.238", "www.google.com": "142.251.42.228",
            "dns.google": "8.8.8.8", "hinet.net": "203.66.32.145", "localhost": "127.0.0.1",
            "nas.local": "192.168.50.20", "printer.local": "192.168.50.30"}
FINAL_HOST = {"142.251.42.238": "tsa01s11-in-f14.1e100.net", "8.8.8.8": "dns.google",
              "1.1.1.1": "one.one.one.one"}
WAN_ROUTE = [
    ("192.168.50.1", "router.lan", (0.0, 0.0, 0.0)),
    ("10.32.0.1", "", (2.0, 1.0, 2.0)),
    (None, "", (None, None, None)),
    ("168.95.229.42", "tpdb-3301.hinet.net", (4.0, 4.0, 5.0)),
    ("220.128.2.85", "tpdb-3032.hinet.net", (5.0, 4.0, 4.0)),
    ("211.22.226.78", "211-22-226-78.hinet-ip.hinet.net", (6.0, 5.0, 6.0)),
    ("72.14.202.18", "", (7.0, 6.0, 7.0)),
    ("142.250.226.41", "", (8.0, 7.0, 8.0)),
]


def _is_ip(t):
    from .validators import is_ipv4, is_ipv6
    return is_ipv4(t) or is_ipv6(t, allow_zone=True)


FAKE_DNS6 = {
    "google.com": "2404:6800:4012:4::200e",
    "www.google.com": "2404:6800:4012:4::2004",
    "dns.google": "2001:4860:4860::8888",
    "localhost": "::1",
    "nas.local": "2001:db8:50::20",
}


def _fake_resolve(target: str, family: str = "auto") -> str:
    from .validators import is_ipv6, normalize_ipv6
    t = (target or "").strip().lower()
    if is_ipv6(t, allow_zone=True):
        return normalize_ipv6(t)
    if _is_ip(t):
        return t
    if t.endswith(".invalid") or "nohost" in t:
        raise BackendError(f"無法解析主機名稱「{target}」，請確認名稱或 DNS 設定。")
    if family == "ipv6":
        if t in FAKE_DNS6:
            return FAKE_DNS6[t]
        h = hashlib.md5(t.encode()).digest()
        return f"2001:db8:{h[0]:x}::{h[1]:x}{h[2]:02x}"
    if t in FAKE_DNS:
        return FAKE_DNS[t]
    h = hashlib.md5(t.encode()).digest()
    return f"104.{h[0] % 200 + 16}.{h[1]}.{h[2] % 250 + 1}"


def _kind(ip: str) -> str:
    """lan = 區網（<1~2ms）；dead = 不通；wan = 網際網路。"""
    if ip.startswith(("192.168.60.", "10.255.")) or ip.endswith(".254.254"):
        return "dead"
    if ip.startswith(("192.168.", "10.", "172.16.", "127.", "fe80:", "fd", "fc", "2001:db8:50:", "::1")):
        return "lan"
    return "wan"
