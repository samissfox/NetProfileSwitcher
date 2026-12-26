"""設定檔與網卡狀態的資料模型。"""

from __future__ import annotations

from dataclasses import dataclass, field


def _as_bool(value: object, default: bool = False) -> bool:
    if isinstance(value, bool):
        return value
    if value is None:
        return default
    if isinstance(value, (int, float)):
        return bool(value)
    if isinstance(value, str):
        return value.strip().lower() in {"1", "true", "yes", "on"}
    return default


def _as_text(value: object) -> str:
    if value is None:
        return ""
    return str(value).strip()


def _as_vlan(value: object) -> int:
    if value is None or value == "":
        return 0
    vlan_id = int(value)
    if vlan_id < 0 or vlan_id > 4094:
        raise ValueError(f"VLAN ID 超出範圍：{vlan_id}")
    return vlan_id


def _as_ipv6_mode(value: object, default: str = "keep") -> str:
    text = _as_text(value).lower()
    if text in {"keep", "auto", "static"}:
        return text
    return default


def _as_ipv6_prefix(value: object, default: int = 64) -> int:
    if value is None or value == "" or isinstance(value, bool):
        return default
    raw = str(value).strip().lstrip("/")
    try:
        prefix = int(raw)
    except ValueError:
        return default
    return prefix if 1 <= prefix <= 128 else default


def _as_dock_side(value: object) -> str:
    text = _as_text(value).lower()
    if text in {"none", "left", "right"}:
        return text
    return "none"


def _as_optional_int(value: object) -> int | None:
    if value is None or value == "" or isinstance(value, bool):
        return None
    try:
        return int(value)
    except (TypeError, ValueError):
        return None


def _as_window_pos(value: object) -> list[int] | None:
    if not isinstance(value, (list, tuple)) or len(value) != 2:
        return None
    x = _as_optional_int(value[0])
    y = _as_optional_int(value[1])
    if x is None or y is None:
        return None
    return [x, y]


@dataclass
class Profile:
    id: int
    name: str
    adapter_name: str
    dhcp_enabled: bool
    ip_address: str
    subnet_mask: str
    gateway: str
    dns_dhcp: bool
    dns_primary: str
    dns_secondary: str
    vlan_id: int
    ipv6_mode: str = "keep"          # "keep" | "auto" | "static"
    ipv6_address: str = ""
    ipv6_prefix: int = 64
    ipv6_gateway: str = ""
    ipv6_dns_mode: str = "keep"      # "keep" | "auto" | "static"
    ipv6_dns_primary: str = ""
    ipv6_dns_secondary: str = ""

    def summary(self) -> str:
        if self.dhcp_enabled:
            base = "DHCP 自動取得"
        else:
            base = self.ip_address.strip() or "未設定 IP"
        if self.vlan_id:
            return f"{base} | VLAN: {self.vlan_id}"
        return base

    def summary_ipv6(self) -> str:
        if self.ipv6_mode == "keep":
            return "不變更 IPv6"
        if self.ipv6_mode == "auto":
            return "SLAAC / DHCPv6"
        ip6 = self.ipv6_address.strip()
        return f"{ip6}/{self.ipv6_prefix}" if ip6 else "未設定 IPv6"

    def to_dict(self) -> dict:
        return {
            "id": self.id,
            "name": self.name,
            "adapter_name": self.adapter_name,
            "dhcp_enabled": self.dhcp_enabled,
            "ip_address": self.ip_address,
            "subnet_mask": self.subnet_mask,
            "gateway": self.gateway,
            "dns_dhcp": self.dns_dhcp,
            "dns_primary": self.dns_primary,
            "dns_secondary": self.dns_secondary,
            "vlan_id": self.vlan_id,
            "ipv6_mode": _as_ipv6_mode(self.ipv6_mode, "keep"),
            "ipv6_address": self.ipv6_address,
            "ipv6_prefix": _as_ipv6_prefix(self.ipv6_prefix, 64),
            "ipv6_gateway": self.ipv6_gateway,
            "ipv6_dns_mode": _as_ipv6_mode(self.ipv6_dns_mode, "keep"),
            "ipv6_dns_primary": self.ipv6_dns_primary,
            "ipv6_dns_secondary": self.ipv6_dns_secondary,
        }

    @classmethod
    def from_dict(cls, raw: object) -> "Profile":
        if not isinstance(raw, dict):
            raise ValueError("組別格式不正確")
        if "id" not in raw:
            raise ValueError("組別缺少 id")
        profile_id = int(raw["id"])
        return cls(
            id=profile_id,
            name=_as_text(raw.get("name")) or f"組別 {profile_id}",
            adapter_name=_as_text(raw.get("adapter_name")) or "Ethernet",
            dhcp_enabled=_as_bool(raw.get("dhcp_enabled"), False),
            ip_address=_as_text(raw.get("ip_address")),
            subnet_mask=_as_text(raw.get("subnet_mask")),
            gateway=_as_text(raw.get("gateway")),
            dns_dhcp=_as_bool(raw.get("dns_dhcp"), False),
            dns_primary=_as_text(raw.get("dns_primary")),
            dns_secondary=_as_text(raw.get("dns_secondary")),
            vlan_id=_as_vlan(raw.get("vlan_id", 0)),
            ipv6_mode=_as_ipv6_mode(raw.get("ipv6_mode"), "keep"),
            ipv6_address=_as_text(raw.get("ipv6_address")),
            ipv6_prefix=_as_ipv6_prefix(raw.get("ipv6_prefix"), 64),
            ipv6_gateway=_as_text(raw.get("ipv6_gateway")),
            ipv6_dns_mode=_as_ipv6_mode(raw.get("ipv6_dns_mode"), "keep"),
            ipv6_dns_primary=_as_text(raw.get("ipv6_dns_primary")),
            ipv6_dns_secondary=_as_text(raw.get("ipv6_dns_secondary")),
        )


@dataclass
class AppConfig:
    always_on_top: bool
    last_active_profile_id: int | None
    monitored_adapter: str
    profiles: list[Profile]
    dock_side: str = "none"
    dock_center_y: int | None = None
    window_pos: list[int] | None = None
    last_tab: int = 0
    tools: dict | None = None
    auto_refresh: bool = True
    auto_refresh_interval_ms: int = 3000
    ip_view_mode: str = "v4"         # "v4" | "v6"

    def profile_by_id(self, profile_id: int) -> Profile:
        for profile in self.profiles:
            if profile.id == profile_id:
                return profile
        raise KeyError(profile_id)

    def to_dict(self) -> dict:
        interval = int(self.auto_refresh_interval_ms or 3000)
        interval = max(1000, min(60000, interval))
        return {
            "app_settings": {
                "always_on_top": self.always_on_top,
                "last_active_profile_id": self.last_active_profile_id,
                "monitored_adapter": self.monitored_adapter,
                "dock_side": self.dock_side if self.dock_side in {"none", "left", "right"} else "none",
                "dock_center_y": self.dock_center_y,
                "window_pos": list(self.window_pos) if self.window_pos else None,
                "last_tab": self.last_tab if self.last_tab in range(5) else 0,
                "tools": self.tools if isinstance(self.tools, dict) else {},
                "auto_refresh": bool(self.auto_refresh),
                "auto_refresh_interval_ms": interval,
                "ip_view_mode": self.ip_view_mode if self.ip_view_mode in {"v4", "v6"} else "v4",
            },
            "profiles": [profile.to_dict() for profile in self.profiles],
        }

    @classmethod
    def from_dict(cls, raw: object) -> "AppConfig":
        if not isinstance(raw, dict):
            raise ValueError("設定檔格式不正確")
        settings = raw.get("app_settings") or {}
        if not isinstance(settings, dict):
            raise ValueError("app_settings 格式不正確")
        profiles_raw = raw.get("profiles")
        if not isinstance(profiles_raw, list):
            raise ValueError("profiles 格式不正確")

        parsed: dict[int, Profile] = {}
        for item in profiles_raw:
            profile = Profile.from_dict(item)
            if profile.id in range(1, 7):
                parsed[profile.id] = profile

        if len(parsed) == 6:
            profiles = [parsed[profile_id] for profile_id in range(1, 7)]
        else:
            defaults = {profile.id: profile for profile in default_profiles()}
            profiles = [parsed.get(profile_id) or defaults[profile_id] for profile_id in range(1, 7)]

        last_raw = settings.get("last_active_profile_id", 1)
        last_id: int | None
        if last_raw is None or last_raw == "":
            last_id = None
        else:
            last_id = int(last_raw)
            if last_id not in range(1, 7):
                last_id = None

        monitored = _as_text(settings.get("monitored_adapter")) or "Ethernet"
        last_tab = _as_optional_int(settings.get("last_tab"))
        if last_tab is None or last_tab not in range(5):
            last_tab = 0
        tools = settings.get("tools") if isinstance(settings.get("tools"), dict) else {}
        interval_raw = _as_optional_int(settings.get("auto_refresh_interval_ms"))
        interval = 3000 if interval_raw is None else max(1000, min(60000, interval_raw))
        return cls(
            always_on_top=_as_bool(settings.get("always_on_top"), False),
            last_active_profile_id=last_id,
            monitored_adapter=monitored,
            profiles=profiles,
            dock_side=_as_dock_side(settings.get("dock_side")),
            dock_center_y=_as_optional_int(settings.get("dock_center_y")),
            window_pos=_as_window_pos(settings.get("window_pos")),
            last_tab=last_tab,
            tools=tools,
            auto_refresh=_as_bool(settings.get("auto_refresh"), True),
            auto_refresh_interval_ms=interval,
            ip_view_mode=_as_text(settings.get("ip_view_mode")).lower() if _as_text(settings.get("ip_view_mode")).lower() in {"v4", "v6"} else "v4",
        )


@dataclass
class AdapterInfo:
    name: str
    description: str
    status: str
    mac: str
    if_index: int
    hardware: bool


@dataclass
class AdapterSnapshot:
    name: str
    description: str
    status: str
    mac: str
    dhcp_enabled: bool
    ip_address: str
    subnet_mask: str
    gateway: str
    dns_dhcp: bool
    dns_servers: list[str]
    vlan_supported: bool
    vlan_id: int | None
    ipv6_dhcp_enabled: bool = True
    ipv6_address: str = ""
    ipv6_link_local: str = ""
    ipv6_prefix: int = 0
    ipv6_gateway: str = ""
    ipv6_dns_dhcp: bool = True
    ipv6_dns_servers: list[str] = field(default_factory=list)

    @property
    def dns_primary(self) -> str:
        return self.dns_servers[0] if self.dns_servers else ""

    @property
    def dns_secondary(self) -> str:
        return self.dns_servers[1] if len(self.dns_servers) > 1 else ""

    @property
    def ipv6_dns_primary(self) -> str:
        return self.ipv6_dns_servers[0] if self.ipv6_dns_servers else ""

    @property
    def ipv6_dns_secondary(self) -> str:
        return self.ipv6_dns_servers[1] if len(self.ipv6_dns_servers) > 1 else ""


def default_profiles() -> list[Profile]:
    rows = [
        (1, "組別 1 - 公司內網", False, "192.168.1.100", "255.255.255.0", "192.168.1.1", False, "8.8.8.8", "1.1.1.1", 0),
        (2, "組別 2 - 設備測試網段 (VLAN 10)", False, "10.0.10.50", "255.255.255.0", "10.0.10.254", False, "10.0.10.1", "", 10),
        (3, "組別 3 - 自動取得 (DHCP)", True, "", "", "", True, "", "", 0),
        (4, "組別 4 - 實驗室", False, "192.168.50.20", "255.255.255.0", "192.168.50.1", False, "192.168.50.1", "", 50),
        (5, "組別 5 - 客網", False, "172.16.20.30", "255.255.255.0", "172.16.20.1", False, "8.8.8.8", "8.8.4.4", 20),
        (6, "組別 6 - 隔離網段", False, "10.10.10.10", "255.255.255.0", "", False, "", "", 0),
    ]
    profiles: list[Profile] = []
    for row in rows:
        profiles.append(
            Profile(
                id=row[0],
                name=row[1],
                adapter_name="Ethernet",
                dhcp_enabled=row[2],
                ip_address=row[3],
                subnet_mask=row[4],
                gateway=row[5],
                dns_dhcp=row[6],
                dns_primary=row[7],
                dns_secondary=row[8],
                vlan_id=row[9],
            )
        )
    return profiles


def default_config() -> AppConfig:
    return AppConfig(
        always_on_top=False,
        last_active_profile_id=1,
        monitored_adapter="Ethernet",
        profiles=default_profiles(),
    )
