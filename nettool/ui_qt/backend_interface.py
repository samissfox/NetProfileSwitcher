# -*- coding: utf-8 -*-
"""
backend_interface.py — UI 與底層網路控制邏輯之間的「合約」

新 UI 只透過 `NetworkBackend` 這個介面和後端溝通。
你既有的網路控制程式（netsh / PowerShell / WMI 呼叫）只要包成一個
繼承 NetworkBackend 的類別，實作下面幾個方法即可接上新 UI。
實際實作請見 real_backend.py（以及模擬後端 mock_backend.py）。

執行緒注意事項：
  * list_adapters()、get_status()、apply_profile() 會在「背景執行緒」(QThread)
    中被呼叫，可以放心 blocking（例如等待網卡重啟 1~5 秒）。
  * 這些方法內「不要」操作任何 UI 元件，也不要跳 MessageBox；
    有錯誤請直接 raise BackendError(訊息)，UI 會負責顯示錯誤視窗。
  * load_config()/save_config()/detect_active_profile() 在 UI 執行緒呼叫，請保持快速。
"""
from __future__ import annotations

import copy
import json
import os
import sys
import threading
from abc import ABC, abstractmethod
from typing import Any, Callable, Optional, TypedDict

#: 串流事件回呼：工具方法在背景執行緒呼叫 emit({...})
Emit = Callable[[dict], None]


# ----------------------------------------------------------------------------
# 資料結構（皆為一般 dict，方便直接 json 存取；TypedDict 只是型別說明）
# ----------------------------------------------------------------------------
class AdapterInfo(TypedDict, total=False):
    name: str            # 介面名稱，例如 "區域連線 2"（= profile["adapter_name"]）
    description: str     # 驅動描述，例如 "Intel(R) Ethernet Connection I217-V"
    connected: bool      # 是否已連線
    vlan_supported: bool # 驅動是否支援 VLAN ID 屬性（可省略）


class AdapterStatus(TypedDict, total=False):
    adapter_name: str
    description: str
    connected: bool
    dhcp_enabled: bool
    ip_address: str      # "" 表示沒有 IP
    subnet_mask: str     # 點分十進位，例如 "255.255.255.0"
    gateway: str
    dns_dhcp: bool       # DNS 是否為自動取得（無法判斷可省略）
    dns_primary: str
    dns_secondary: str
    vlan_id: Optional[int]   # None = 網卡不支援 / 無法讀取 → UI 顯示 N/A
    # IPv6 雙堆疊欄位（向下相容，可省略）
    ipv6_dhcp_enabled: bool
    ipv6_address: str
    ipv6_link_local: str
    ipv6_prefix: int
    ipv6_gateway: str
    ipv6_dns_dhcp: bool
    ipv6_dns_primary: str
    ipv6_dns_secondary: str


class ApplyResult(TypedDict, total=False):
    ok: bool
    warnings: list       # 非致命警告，例如「網卡不支援 VLAN，但 IP/DNS 已套用」
    message: str


class BackendError(Exception):
    """後端致命錯誤。訊息會原封不動顯示在錯誤 MessageBox 上（請寫中文）。"""


# ----------------------------------------------------------------------------
# config.json 預設範本（結構與規格書第 5 章相同，app_settings 只「新增」鍵）
# ----------------------------------------------------------------------------
DEFAULT_APP_SETTINGS: dict[str, Any] = {
    "always_on_top": False,
    "last_active_profile_id": 1,
    "monitored_adapter": "Ethernet",
    # ↓ 新 UI 新增的鍵（舊版程式讀不到也不影響）
    "dock_side": "none",        # "none" | "left" | "right"
    "dock_center_y": None,      # 停靠時視窗垂直中心（螢幕座標），None = 置中
    "window_pos": None,         # [x, y] 未停靠時的視窗位置
    "last_tab": 0,              # 0 切換 / 1 手動設定 / 2 Ping / 3 Tracert / 4 Port 掃描
    "tools": None,              # 網路工具的上次輸入，見 DEFAULT_TOOLS
    "auto_refresh": True,       # 是否啟用背景自動刷新網卡狀態
    "auto_refresh_interval_ms": 3000,  # 自動刷新間隔（毫秒，1000~60000）
    "ip_view_mode": "v4",       # "v4" | "v6" 側邊撥桿目前顯示協議
}

DEFAULT_TOOLS: dict[str, Any] = {
    "ping":    {"target": "", "count": 4, "continuous": False, "timeout_ms": 1000},
    "tracert": {"target": "8.8.8.8", "max_hops": 30, "timeout_ms": 1000, "resolve": False},
    "scan":    {"target": "", "preset": "common", "ports": "", "timeout_ms": 400,
                "concurrency": 100, "show_closed": False, "tnc": False},
    "recent_targets": [],       # 最近使用的目標（最多 8 筆）
}


def blank_profile(pid: int) -> dict:
    return {
        "id": pid,
        "name": f"組別 {pid}",
        "adapter_name": "Ethernet",
        "dhcp_enabled": True,
        "ip_address": "",
        "subnet_mask": "",
        "gateway": "",
        "dns_dhcp": True,
        "dns_primary": "",
        "dns_secondary": "",
        "vlan_id": 0,
        "ipv6_mode": "keep",
        "ipv6_address": "",
        "ipv6_prefix": 64,
        "ipv6_gateway": "",
        "ipv6_dns_mode": "keep",
        "ipv6_dns_primary": "",
        "ipv6_dns_secondary": "",
    }


def app_dir() -> str:
    """執行檔（PyInstaller）或 main.py 所在目錄；config.json 放這裡。"""
    if getattr(sys, "frozen", False):
        return os.path.dirname(os.path.abspath(sys.executable))
    return os.path.dirname(os.path.abspath(sys.modules["__main__"].__file__)) \
        if hasattr(sys.modules.get("__main__"), "__file__") else os.getcwd()


def normalize_config(cfg: dict) -> dict:
    """補齊缺漏的鍵、確保剛好 6 組（不會刪除使用者自己多加的鍵）。"""
    cfg = copy.deepcopy(cfg) if cfg else {}
    settings = cfg.setdefault("app_settings", {})
    for k, v in DEFAULT_APP_SETTINGS.items():
        settings.setdefault(k, copy.deepcopy(v))
    tools = settings.get("tools") if isinstance(settings.get("tools"), dict) else {}
    for k, v in DEFAULT_TOOLS.items():
        if isinstance(v, dict):
            cur = tools.get(k) if isinstance(tools.get(k), dict) else {}
            tools[k] = {**copy.deepcopy(v), **cur}
        else:
            tools.setdefault(k, copy.deepcopy(v))
    settings["tools"] = tools
    if settings.get("dock_side") not in ("none", "left", "right"):
        settings["dock_side"] = "none"
    profiles = cfg.get("profiles") or []
    by_id = {int(p.get("id", i + 1)): p for i, p in enumerate(profiles)}
    out = []
    for pid in range(1, 7):
        p = blank_profile(pid)
        p.update(by_id.get(pid, {}))
        p["id"] = pid
        try:
            p["vlan_id"] = int(p.get("vlan_id") or 0)
        except (TypeError, ValueError):
            p["vlan_id"] = 0
        out.append(p)
    # 保留 id > 6 的組別（若使用者有），UI 只顯示前 6 組
    out += [p for pid, p in sorted(by_id.items()) if pid > 6]
    cfg["profiles"] = out
    return cfg


# ----------------------------------------------------------------------------
# 介面本體
# ----------------------------------------------------------------------------
class NetworkBackend(ABC):
    """新 UI 需要的所有後端能力。"""

    #: config.json 完整路徑（顯示在主視窗頁尾）
    config_path: str = ""

    # ---- 網卡 --------------------------------------------------------------
    @abstractmethod
    def list_adapters(self) -> list[AdapterInfo]:
        """回傳系統所有實體 / 虛擬網卡。（背景執行緒）"""

    @abstractmethod
    def get_status(self, adapter_name: str) -> AdapterStatus:
        """讀取指定網卡目前「實際」的 IP / 遮罩 / 閘道 / DNS / VLAN。（背景執行緒）"""

    def refresh_state(self, preferred_adapters: list[str] | tuple[str, ...] = ()) -> tuple[list[AdapterInfo], AdapterStatus]:
        """同時讀取網卡清單與首選網卡狀態。實作層可覆寫以合併為單次系統查詢。（背景執行緒）"""
        adapters = self.list_adapters()
        names = [a["name"] for a in adapters]
        picked = ""
        for candidate in preferred_adapters:
            if candidate and candidate in names:
                picked = candidate
                break
        if not picked:
            connected = [a["name"] for a in adapters if a.get("connected")]
            fallback = preferred_adapters[0] if preferred_adapters else ""
            picked = (connected or names or [fallback])[0]
        return adapters, self.get_status(picked) if picked else {}

    @abstractmethod
    def apply_profile(self, profile: dict) -> Optional[ApplyResult]:
        """
        依序套用 VLAN → IP/遮罩/閘道 → DNS，並等待網卡就緒。（背景執行緒，可 blocking）
        * 致命錯誤：raise BackendError("清楚的中文訊息")
        * 非致命（例如驅動不支援 VLAN）：回傳 {"ok": True, "warnings": ["…"]}
        """

    def restore_dhcp(self, adapter_name: str) -> Optional[ApplyResult]:
        """
        清除指定網卡的固定 IP、DNS 與 VLAN，改回 DHCP。（背景執行緒，可 blocking）
        致命錯誤：raise BackendError("清楚的中文訊息")
        """
        raise BackendError("此後端尚未支援恢復 DHCP。")

    # ---- 網路工具（串流、可取消）--------------------------------------------
    #
    # 三個方法都在「背景執行緒」執行，透過 emit(dict) 逐筆回報結果，並定期檢查
    # cancel.is_set()，被設定後必須盡快 return（有子行程就 kill）。
    # 目標無法解析等錯誤 → raise BackendError("中文訊息")（UI 會顯示在結果區）。
    #
    # 事件格式：
    #   Ping   : {"type":"start","target","ip","bytes"}
    #            {"type":"reply","seq","ip","bytes","time_ms","ttl"}   time_ms=0.0 代表 <1ms
    #            {"type":"timeout","seq","message"}
    #            {"type":"error","seq","message"}        例如「目的地主機無法連線」
    #   Tracert: {"type":"start","target","ip","max_hops"}
    #            {"type":"hop","hop","rtts":[float|None]*3,"ip","host"}   None = *
    #            {"type":"done","reached":bool}
    #   Scan   : {"type":"start","target","ip","total","mode":"connect|tnc"}
    #            {"type":"dns","name","ip","addresses","succeeded"}          mode=tnc
    #            {"type":"route","hops":[ip...],"ping"}                      mode=tnc
    #            {"type":"port","port","state":"open|closed|filtered","ms","service"}
    #            tnc 時 port 另帶 handshake=True、listen、source、interface
    #
    # 預設實作：Windows 呼叫 ping.exe / tracert.exe（隱藏視窗、逐行解析，中英文輸出皆可），
    # Port 掃描用純 socket TCP connect（跨平台）。見 net_tools.py；不需要可直接沿用。

    def ping(self, target: str, count: int, timeout_ms: int,
             cancel: threading.Event, emit: Emit, family: str = "auto") -> None:
        """count <= 0 → 連續 Ping 直到取消。family: 'auto' | 'ipv4' | 'ipv6'。"""
        if sys.platform != "win32":
            raise BackendError("Ping 預設實作使用 Windows ping.exe；請在 Windows 執行或覆寫此方法。")
        from .net_tools import windows_ping
        windows_ping(target, count, timeout_ms, cancel, emit, family=family)

    def ping_sweep(self, target: str, ips: list[str], timeout_ms: int, concurrency: int,
                   cancel: threading.Event, emit: Emit) -> None:
        """單一 C 網段高並發快速輪詢（ICMP + Windows SendARP 混合探測）。"""
        if sys.platform != "win32":
            raise BackendError("同網段快速掃描預設使用 Windows ICMP / SendARP API；請在 Windows 執行或覆寫此方法。")
        from .net_tools import windows_ping_sweep
        windows_ping_sweep(target, ips, timeout_ms, concurrency, cancel, emit)

    def ping_ndp(self, target: str, timeout_ms: int,
                 cancel: threading.Event, emit: Emit) -> None:
        """IPv6 同網段鄰居探索（ICMPv6 Multicast + Windows NDP 鄰居表 + 離線 OUI）。"""
        if sys.platform != "win32":
            raise BackendError("IPv6 鄰居探索預設使用 Windows NDP API；請在 Windows 執行或覆寫此方法。")
        from .net_tools import windows_ndp_discover
        windows_ndp_discover(target, timeout_ms, cancel, emit)

    def tracert(self, target: str, max_hops: int, timeout_ms: int, resolve: bool,
                cancel: threading.Event, emit: Emit, family: str = "auto") -> None:
        if sys.platform != "win32":
            raise BackendError("Tracert 預設實作使用 Windows tracert.exe；請在 Windows 執行或覆寫此方法。")
        from .net_tools import windows_tracert
        windows_tracert(target, max_hops, timeout_ms, resolve, cancel, emit, family=family)

    def scan_ports(self, target: str, ports: list, timeout_ms: int, concurrency: int,
                   cancel: threading.Event, emit: Emit, mode: str = "connect",
                   family: str = "auto") -> None:
        if mode == "tnc":
            if sys.platform != "win32":
                raise BackendError("Test-NetConnection 只支援 Windows。")
            from .net_tools import tnc_scan
            tnc_scan(target, ports, cancel, emit)
            return
        from .net_tools import tcp_scan
        tcp_scan(target, ports, timeout_ms, concurrency, cancel, emit, family=family)

    # ---- 比對 --------------------------------------------------------------
    def detect_active_profile(self, status: AdapterStatus, profiles: list[dict],
                              last_active_id: Optional[int] = None) -> Optional[int]:
        """
        規格書 4.2：將實際狀態與 6 組設定比對，完全吻合者回傳其 id，否則 None。
        預設實作已可直接使用；若你原本就有比對函式，可覆寫此方法改呼叫你的版本。
        """
        if not status or not status.get("connected", True) and not status.get("ip_address"):
            return None
        matches = [p["id"] for p in profiles[:6] if profile_matches(p, status)]
        if not matches:
            return None
        if last_active_id in matches:
            return last_active_id
        return matches[0]

    # ---- 設定檔 ------------------------------------------------------------
    def default_config(self) -> dict:
        return normalize_config({"app_settings": {}, "profiles": []})

    def load_config(self) -> dict:
        """讀取 config.json；不存在時自動產生 6 組預設範本。"""
        path = self.config_path or os.path.join(app_dir(), "config.json")
        self.config_path = path
        if not os.path.exists(path):
            cfg = self.default_config()
            self.save_config(cfg)
            return cfg
        with open(path, "r", encoding="utf-8") as f:
            return normalize_config(json.load(f))

    def save_config(self, cfg: dict) -> None:
        path = self.config_path or os.path.join(app_dir(), "config.json")
        self.config_path = path
        tmp = path + ".tmp"
        with open(tmp, "w", encoding="utf-8") as f:
            json.dump(cfg, f, ensure_ascii=False, indent=2)
        os.replace(tmp, path)


# ----------------------------------------------------------------------------
# 比對輔助
# ----------------------------------------------------------------------------
def _s(v) -> str:
    return (v or "").strip()


def _norm_mask(v) -> str:
    from .validators import normalize_mask

    raw = _s(v)
    if not raw:
        return ""
    return normalize_mask(raw) or raw


def profile_matches(p: dict, st: AdapterStatus) -> bool:
    st_adapter = _s(st.get("adapter_name"))
    p_adapter = _s(p.get("adapter_name"))
    if st_adapter or "adapter_name" in st:
        if p_adapter.casefold() != st_adapter.casefold():
            return False

    if bool(p.get("dhcp_enabled")) != bool(st.get("dhcp_enabled")):
        return False
    if not p.get("dhcp_enabled"):
        if _s(p.get("ip_address")) != _s(st.get("ip_address")):
            return False
        if _norm_mask(p.get("subnet_mask")) != _norm_mask(st.get("subnet_mask")):
            return False
        if _s(p.get("gateway")) != _s(st.get("gateway")):
            return False

    profile_vlan = int(p.get("vlan_id") or 0)
    st_vlan = st.get("vlan_id")
    if st_vlan is None:
        if profile_vlan != 0:
            return False
    elif profile_vlan != int(st_vlan or 0):
        return False

    want_dns = [x for x in (_s(p.get("dns_primary")), _s(p.get("dns_secondary"))) if x]
    have_dns = [x for x in (_s(st.get("dns_primary")), _s(st.get("dns_secondary"))) if x]
    if bool(p.get("dns_dhcp")):
        if "dns_dhcp" in st and not bool(st.get("dns_dhcp")):
            return False
    elif not want_dns:
        # 固定 DNS 且主/次皆留空代表未設靜態 DNS（Windows 清除 NameServer 後 dns_dhcp 會顯示為 True）
        if "dns_dhcp" in st and not bool(st.get("dns_dhcp")) and have_dns:
            return False
        if "dns_dhcp" not in st and have_dns:
            return False
    else:
        if "dns_dhcp" in st and bool(st.get("dns_dhcp")):
            return False
        if want_dns != have_dns:
            return False

    # IPv6 比對（ipv6_mode == "keep" 時略過）
    from .validators import normalize_ipv6
    v6_mode = _s(p.get("ipv6_mode")).lower() or "keep"
    if v6_mode == "auto":
        if "ipv6_dhcp_enabled" in st and not bool(st.get("ipv6_dhcp_enabled")):
            return False
    elif v6_mode == "static":
        if "ipv6_dhcp_enabled" in st and bool(st.get("ipv6_dhcp_enabled")):
            return False
        if normalize_ipv6(_s(p.get("ipv6_address"))) != normalize_ipv6(_s(st.get("ipv6_address"))):
            return False
        if int(p.get("ipv6_prefix") or 64) != int(st.get("ipv6_prefix") or 0):
            return False
        if normalize_ipv6(_s(p.get("ipv6_gateway"))) != normalize_ipv6(_s(st.get("ipv6_gateway"))):
            return False

    v6_dns_mode = _s(p.get("ipv6_dns_mode")).lower() or "keep"
    if v6_dns_mode == "auto":
        if "ipv6_dns_dhcp" in st and not bool(st.get("ipv6_dns_dhcp")):
            return False
    elif v6_dns_mode == "static":
        want6 = [normalize_ipv6(x) for x in (_s(p.get("ipv6_dns_primary")), _s(p.get("ipv6_dns_secondary"))) if x]
        have6 = [normalize_ipv6(x) for x in (_s(st.get("ipv6_dns_primary")), _s(st.get("ipv6_dns_secondary"))) if x]
        if not want6:
            if "ipv6_dns_dhcp" in st and not bool(st.get("ipv6_dns_dhcp")) and have6:
                return False
        else:
            if "ipv6_dns_dhcp" in st and bool(st.get("ipv6_dns_dhcp")):
                return False
            if want6 != have6:
                return False
    return True
