"""IPv4 / IPv6、子網路遮罩、前置長度與 VLAN 的格式檢查（核心與 UI 共用單一驗證規則）。"""

from __future__ import annotations

import ipaddress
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
COMMON_IPV6_PREFIXES = (48, 56, 60, 64, 80, 96, 112, 120, 126, 127, 128)


def is_ipv4(value: str) -> bool:
    text = (value or "").strip()
    return bool(_IPV4_RE.fullmatch(text))


def _strip_ipv6_brackets(value: str) -> str:
    text = (value or "").strip()
    if text.startswith("[") and text.endswith("]"):
        return text[1:-1].strip()
    return text


def is_ipv6(value: str, *, allow_zone: bool = False) -> bool:
    """驗證合法 IPv6 位址（預設不允許 zone index %eth0；工具查詢時可開啟 allow_zone）。"""
    text = _strip_ipv6_brackets(value)
    if not text or ":" not in text:
        return False
    if "%" in text:
        if not allow_zone:
            return False
        addr_part, zone = text.split("%", 1)
        if not zone or any(ch.isspace() for ch in zone):
            return False
        text = addr_part
    try:
        ipaddress.IPv6Address(text)
    except ValueError:
        return False
    return True


def normalize_ipv6(value: str) -> str:
    """將合法 IPv6 轉為 RFC 5952 標準壓縮格式（小寫），非法時回傳去空白原字串。"""
    raw = _strip_ipv6_brackets(value)
    if not raw:
        return ""
    zone = ""
    addr_part = raw
    if "%" in raw:
        addr_part, zone = raw.split("%", 1)
    try:
        compressed = str(ipaddress.IPv6Address(addr_part))
    except ValueError:
        return raw
    return f"{compressed}%{zone}" if zone else compressed


def parse_ipv6_prefix(text: Any) -> tuple[int | None, str | None]:
    if isinstance(text, bool):
        return None, "IPv6 前置長度必須是 1 到 128 的整數。"
    if text is None or str(text).strip() == "":
        return 64, None
    raw = str(text).strip()
    if raw.startswith("/"):
        raw = raw[1:].strip()
    if not re.fullmatch(r"\d{1,3}", raw):
        return None, "IPv6 前置長度必須是 1 到 128 的整數（例：64 或 /64）。"
    val = int(raw)
    if not (1 <= val <= 128):
        return None, "IPv6 前置長度必須介於 1 到 128。"
    return val, None


def validate_ipv6_prefix(value: Any) -> str | None:
    _, err = parse_ipv6_prefix(value)
    return err


def _is_forbidden_static_ipv6(addr_str: str) -> bool:
    try:
        addr = ipaddress.IPv6Address(_strip_ipv6_brackets(addr_str))
    except ValueError:
        return True
    return addr.is_unspecified or addr.is_loopback or addr.is_multicast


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

    # ---- IPv6 欄位驗證（ipv6_mode == "keep" 或 "auto" 時不需驗證靜態 IPv6 欄位）----
    ipv6_mode = str(profile.get("ipv6_mode") or "keep").strip().lower()
    if ipv6_mode not in {"keep", "auto", "static"}:
        errors["ipv6_mode"] = "IPv6 模式必須為 keep、auto 或 static。"
    elif ipv6_mode == "static":
        ip6 = str(profile.get("ipv6_address") or "").strip()
        ip6_valid = False
        if not ip6:
            errors["ipv6_address"] = "固定 IPv6 模式需要填寫 IPv6 位址。"
        elif not is_ipv6(ip6, allow_zone=False):
            errors["ipv6_address"] = "IPv6 位址格式不正確（例：2001:db8::10）。"
        elif _is_forbidden_static_ipv6(ip6):
            errors["ipv6_address"] = "IPv6 位址不可為未指定 (::)、回環 (::1) 或群播位址。"
        else:
            ip6_valid = True

        p6_err = validate_ipv6_prefix(profile.get("ipv6_prefix"))
        if p6_err:
            errors["ipv6_prefix"] = p6_err

        gw6 = str(profile.get("ipv6_gateway") or "").strip()
        if gw6:
            if not is_ipv6(gw6, allow_zone=False):
                errors["ipv6_gateway"] = "IPv6 預設閘道格式不正確（可留空，例：fe80::1）。"
            elif _is_forbidden_static_ipv6(gw6):
                errors["ipv6_gateway"] = "IPv6 預設閘道不可為 ::、::1 或群播位址。"
            elif ip6_valid and normalize_ipv6(gw6) == normalize_ipv6(ip6):
                errors["ipv6_gateway"] = "IPv6 預設閘道不可與 IPv6 位址相同。"

    ipv6_dns_mode = str(profile.get("ipv6_dns_mode") or "keep").strip().lower()
    if ipv6_dns_mode not in {"keep", "auto", "static"}:
        errors["ipv6_dns_mode"] = "IPv6 DNS 模式必須為 keep、auto 或 static。"
    elif ipv6_dns_mode == "static":
        dns6_1 = str(profile.get("ipv6_dns_primary") or "").strip()
        dns6_2 = str(profile.get("ipv6_dns_secondary") or "").strip()
        if dns6_2 and not dns6_1:
            errors["ipv6_dns_primary"] = "已填寫次 IPv6 DNS 時，主 IPv6 DNS 不可留空。"
        elif dns6_1:
            if not is_ipv6(dns6_1, allow_zone=False):
                errors["ipv6_dns_primary"] = "主 IPv6 DNS 格式不正確（可留空）。"
            elif _is_forbidden_static_ipv6(dns6_1):
                errors["ipv6_dns_primary"] = "主 IPv6 DNS 不可為 ::、::1 或群播位址。"
        if dns6_2:
            if not is_ipv6(dns6_2, allow_zone=False):
                errors["ipv6_dns_secondary"] = "次 IPv6 DNS 格式不正確（可留空）。"
            elif _is_forbidden_static_ipv6(dns6_2):
                errors["ipv6_dns_secondary"] = "次 IPv6 DNS 不可為 ::、::1 或群播位址。"

    return errors


def validate_profile(profile: Profile) -> list[str]:
    return list(validate_profile_dict(profile.to_dict()).values())
