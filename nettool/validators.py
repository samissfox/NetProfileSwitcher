"""IPv4、子網路遮罩與 VLAN 的格式檢查（核心與 UI 共用單一驗證規則）。"""

from __future__ import annotations

import re
from typing import Any

from .models import Profile

# 不接受前導零，避免 netsh 把 192.168.001.010 解讀錯。
_OCTET = r"(?:0|[1-9]\d?|1\d\d|2[0-4]\d|25[0-5])"
_IPV4_RE = re.compile(rf"^(?:{_OCTET}\.){{3}}{_OCTET}$")
_VLAN_RE = re.compile(r"^\d{1,4}$")
_CIDR_RE = re.compile(r"^/?\s*(\d{1,2})$")
_MASK_WITH_CIDR_RE = re.compile(r"^\s*([\d.]+)\s*(?:\(\s*/\d{1,2}\s*\))?\s*$")

_RESERVED_IPV4 = frozenset({"0.0.0.0", "255.255.255.255"})

COMMON_PREFIXES = (8, 16, 24, 25, 26, 27, 28, 29, 30, 32)


def is_ipv4(value: str) -> bool:
    text = (value or "").strip()
    return bool(_IPV4_RE.fullmatch(text))


def mask_to_prefix(mask: str) -> int:
    text = (mask or "").strip()
    if not _IPV4_RE.fullmatch(text):
        raise ValueError("子網路遮罩格式不正確")
    number = 0
    for part in text.split("."):
        number = (number << 8) | int(part)
    inverted = (~number) & 0xFFFFFFFF
    if inverted & (inverted + 1):
        raise ValueError("子網路遮罩必須是連續的位元")
    return 32 - inverted.bit_length()


def prefix_to_mask(prefix: int) -> str:
    if prefix < 0 or prefix > 32:
        raise ValueError("前置長度必須介於 0 到 32")
    bits = (0xFFFFFFFF << (32 - prefix)) & 0xFFFFFFFF if prefix else 0
    return ".".join(str((bits >> shift) & 0xFF) for shift in (24, 16, 8, 0))


def is_netmask(value: str) -> bool:
    try:
        mask_to_prefix(value)
    except ValueError:
        return False
    return True


def normalize_mask(text: str) -> str | None:
    """接受 '255.255.255.0'、'/24'、'24'、'255.255.255.0 (/24)'，回傳點分遮罩（/1~/32）或 None。"""
    raw = (text or "").strip()
    if not raw:
        return None
    match = _CIDR_RE.fullmatch(raw)
    if match:
        prefix = int(match.group(1))
        return prefix_to_mask(prefix) if 1 <= prefix <= 32 else None
    match = _MASK_WITH_CIDR_RE.fullmatch(raw)
    if not match:
        return None
    try:
        prefix = mask_to_prefix(match.group(1))
    except ValueError:
        return None
    if prefix < 1:
        return None
    return prefix_to_mask(prefix)


def canonical_mask(text: str) -> str:
    raw = (text or "").strip()
    if not raw:
        raise ValueError("請填寫子網路遮罩")
    match = _CIDR_RE.fullmatch(raw)
    if match:
        return prefix_to_mask(int(match.group(1)))
    token = raw.split()[0]
    if token.startswith("/"):
        return prefix_to_mask(int(token[1:]))
    return prefix_to_mask(mask_to_prefix(token))


def mask_choices() -> list[str]:
    return [f"{prefix_to_mask(prefix)} (/{prefix})" for prefix in COMMON_PREFIXES]


def format_mask_choice(mask: str) -> str:
    if not (mask or "").strip():
        return prefix_to_mask(24) + " (/24)"
    try:
        prefix = mask_to_prefix(mask)
    except ValueError:
        return mask.strip()
    return f"{prefix_to_mask(prefix)} (/{prefix})"


def parse_vlan(text: str) -> tuple[int | None, str | None]:
    raw = (text or "").strip()
    if raw == "":
        return 0, None
    if not _VLAN_RE.fullmatch(raw):
        return None, "VLAN ID 必須是 0 到 4094 的整數。"
    value = int(raw)
    if value > 4094:
        return None, "VLAN ID 必須介於 0 到 4094。"
    return value, None


def validate_vlan(value: Any) -> str | None:
    if isinstance(value, bool):
        return "VLAN ID 必須是 0 到 4094 的整數。"
    if value is None or value == "":
        return None
    if isinstance(value, int):
        if 0 <= value <= 4094:
            return None
        return "VLAN ID 必須介於 0 到 4094。"
    _, error = parse_vlan(str(value))
    return error


def validate_profile_dict(profile: dict[str, Any]) -> dict[str, str]:
    """回傳 {欄位鍵: 錯誤訊息}；空 dict 代表全部合法。核心與 UI 共用。"""
    errors: dict[str, str] = {}

    name = str(profile.get("name") or "").strip()
    if not name:
        errors["name"] = "組別名稱為必填。"
    elif len(name) > 80:
        errors["name"] = "組別名稱不可超過 80 個字。"

    adapter_name = str(profile.get("adapter_name") or "").strip()
    if not adapter_name:
        errors["adapter_name"] = "請選擇目標網卡。"

    if not profile.get("dhcp_enabled"):
        ip_address = str(profile.get("ip_address") or "").strip()
        ip_valid = False
        if not ip_address:
            errors["ip_address"] = "固定 IP 模式需要填寫 IPv4 位址。"
        elif not is_ipv4(ip_address):
            errors["ip_address"] = "IPv4 位址格式不正確（每段 0–255）。"
        elif ip_address in _RESERVED_IPV4:
            errors["ip_address"] = "IPv4 位址不可為 0.0.0.0 或 255.255.255.255。"
        else:
            ip_valid = True

        subnet_mask = str(profile.get("subnet_mask") or "").strip()
        if not subnet_mask:
            errors["subnet_mask"] = "固定 IP 模式需要填寫子網路遮罩。"
        elif normalize_mask(subnet_mask) is None:
            errors["subnet_mask"] = "子網路遮罩不合法，例：255.255.255.0 或 /24。"

        gateway = str(profile.get("gateway") or "").strip()
        if gateway:
            if not is_ipv4(gateway):
                errors["gateway"] = "預設閘道格式不正確（可留空）。"
            elif gateway in _RESERVED_IPV4:
                errors["gateway"] = "預設閘道不可為 0.0.0.0 或 255.255.255.255。"
            elif ip_valid and gateway == ip_address:
                errors["gateway"] = "預設閘道不可與 IPv4 位址相同。"

    if not profile.get("dns_dhcp"):
        primary = str(profile.get("dns_primary") or "").strip()
        secondary = str(profile.get("dns_secondary") or "").strip()
        if secondary and not primary:
            errors["dns_primary"] = "已填寫次 DNS 時，主 DNS 不可留空。"
        elif primary:
            if not is_ipv4(primary):
                errors["dns_primary"] = "主 DNS 格式不正確（可留空）。"
            elif primary in _RESERVED_IPV4:
                errors["dns_primary"] = "主 DNS 不可為 0.0.0.0 或 255.255.255.255。"
        if secondary:
            if not is_ipv4(secondary):
                errors["dns_secondary"] = "次 DNS 格式不正確（可留空）。"
            elif secondary in _RESERVED_IPV4:
                errors["dns_secondary"] = "次 DNS 不可為 0.0.0.0 或 255.255.255.255。"

    vlan_error = validate_vlan(profile.get("vlan_id"))
    if vlan_error:
        errors["vlan_id"] = vlan_error

    return errors


def validate_profile(profile: Profile) -> list[str]:
    return list(validate_profile_dict(profile.to_dict()).values())
