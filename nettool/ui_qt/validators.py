# -*- coding: utf-8 -*-
"""欄位驗證（規格書 6-2：Regex 驗證 IPv4、子網路遮罩、VLAN 0~4094）。與核心 nettool.validators 共用規則。"""
from __future__ import annotations

import ipaddress
import re
from typing import Optional

from ..validators import (
    COMMON_IPV6_PREFIXES,
    _CIDR_RE as CIDR_RE,
    _IPV4_RE as IPV4_RE,
    _MASK_WITH_CIDR_RE as MASK_WITH_CIDR_RE,
    is_ipv4,
    is_ipv6,
    mask_to_prefix as _core_mask_to_prefix,
    normalize_ipv6,
    normalize_mask,
    parse_ipv6_prefix,
    prefix_to_mask,
    validate_ipv6_prefix,
    validate_profile_dict,
    validate_vlan,
)

# 下拉選單常用遮罩
COMMON_PREFIXES = [8, 16, 20, 21, 22, 23, 24, 25, 26, 27, 28, 29, 30, 32]


def mask_to_prefix(mask: str) -> Optional[int]:
    """合法（連續 1）遮罩回傳 prefix 長度，否則 None。"""
    try:
        return _core_mask_to_prefix(mask)
    except ValueError:
        return None


def mask_label(prefix: int) -> str:
    return f"{prefix_to_mask(prefix)}  (/{prefix})"


def validate_profile(p: dict) -> dict[str, str]:
    """回傳 {欄位鍵: 錯誤訊息}；空 dict 代表全部合法（與核心 validate_profile 規則一致）。"""
    return validate_profile_dict(p)


# ---------------------------------------------------------------------------
# 網路工具：目標主機 / Port 範圍
# ---------------------------------------------------------------------------
HOST_LABEL_RE = re.compile(r"^(?!-)[A-Za-z0-9-]{1,63}(?<!-)$")


def validate_host(text: str) -> Optional[str]:
    """IPv4、IPv6 或主機名稱（RFC 1123）。合法回傳 None，否則回傳錯誤訊息。"""
    t = (text or "").strip()
    if not t:
        return "請輸入目標 IP 或主機名稱"
    if ":" in t:
        return None if is_ipv6(t, allow_zone=True) else "IPv6 位址格式不正確（例：2001:db8::1 或 fe80::1）"
    if re.fullmatch(r"[\d.]+", t):                  # 全數字 → 必須是合法 IPv4
        return None if is_ipv4(t) else "IPv4 格式不正確（每段 0–255）"
    if len(t) > 253 or " " in t:
        return "主機名稱格式不正確"
    labels = t.rstrip(".").split(".")
    if not all(HOST_LABEL_RE.match(l) for l in labels):
        return "主機名稱格式不正確（僅限英數字、- 與 .）"
    return None


MAX_PORTS = 65535


def parse_ports(text: str) -> list[int]:
    """'22,80,443,8000-8100' → 排序去重的 port 清單；格式錯誤 raise ValueError(中文訊息)。"""
    t = (text or "").replace("，", ",").replace("–", "-").replace("~", "-")
    parts = [p.strip() for p in re.split(r"[,\s;]+", t) if p.strip()]
    if not parts:
        raise ValueError("請輸入要掃描的 Port")
    out: set[int] = set()
    for part in parts:
        m = re.fullmatch(r"(\d{1,5})(?:-(\d{1,5}))?", part)
        if not m:
            raise ValueError(f"「{part}」不是合法的 Port 或範圍")
        a = int(m.group(1)); b = int(m.group(2) or a)
        if not (1 <= a <= 65535 and 1 <= b <= 65535):
            raise ValueError(f"「{part}」超出範圍（1–65535）")
        if b < a:
            raise ValueError(f"「{part}」起始值大於結束值")
        out.update(range(a, b + 1))
    return sorted(out)


def validate_ports(text: str) -> Optional[str]:
    try:
        parse_ports(text)
        return None
    except ValueError as e:
        return str(e)


# ---------------------------------------------------------------------------
# Ping 單一 C 網段範圍解析與嚴格防呆（最多 255 個 IP、前三段須相同）
# ---------------------------------------------------------------------------
MAX_SWEEP_IPS = 255
_RANGE_CANDIDATE_RE = re.compile(r"^\d+(?:\.\d+){1,3}\s*[-–~]\s*.+$")


def is_ping_range(text: str) -> bool:
    """判斷輸入是否為 IPv4 網段範圍語法（含 '/' 或 IPv4 區間連字號，不誤判 IPv6 或一般主機名稱）。"""
    t = (text or "").strip()
    if not t or ":" in t:
        return False
    if "/" in t:
        return True
    return bool(_RANGE_CANDIDATE_RE.match(t))


def parse_ping_range(text: str) -> list[str]:
    """解析單一 C 網段範圍（如 192.168.1.1-254、192.168.1.1-192.168.1.254 或 192.168.1.0/24）。

    嚴格限制：
      - 僅允許單一 C 網段（前三段 IP 必須完全相同）
      - 單次最多 255 個 IP 位址
    違反規則時 raise ValueError(中文提示)。
    """
    raw = (text or "").strip()
    if not raw:
        raise ValueError("請輸入目標 IP、主機名稱或 C 網段範圍")

    if "/" in raw:
        parts = raw.split("/")
        if len(parts) != 2:
            raise ValueError("網段格式不正確，例：192.168.1.0/24")
        ip_part, prefix_part = parts[0].strip(), parts[1].strip()
        if not is_ipv4(ip_part):
            raise ValueError("網段 IPv4 格式不正確，例：192.168.1.0/24")
        if not re.fullmatch(r"\d{1,2}", prefix_part):
            raise ValueError("CIDR 遮罩格式不正確，請輸入 /24 至 /32")
        prefix = int(prefix_part)
        if prefix > 32:
            raise ValueError("CIDR 遮罩超出範圍（須為 /24 至 /32）")
        if prefix < 24:
            raise ValueError(
                f"禁止跨 C 網段掃描：/{prefix} 超過單一 C 網段上限（僅允許 /24 至 /32，最多 {MAX_SWEEP_IPS} 個 IP）"
            )
        net = ipaddress.IPv4Network(f"{ip_part}/{prefix}", strict=False)
        ips = [str(h) for h in (net.hosts() if prefix <= 30 else net)]
        if not ips:
            raise ValueError("此網段沒有可掃描的主機 IP")
        if len(ips) > MAX_SWEEP_IPS:
            raise ValueError(f"單次最多僅允許掃描 {MAX_SWEEP_IPS} 個 IP 位址（目前為 {len(ips)} 個）")
        return ips

    normalized = raw.replace("–", "-").replace("~", "-")
    if "-" not in normalized:
        raise ValueError("範圍格式不正確，例：192.168.1.1-254 或 192.168.1.0/24")
    left, right = [s.strip() for s in normalized.split("-", 1)]
    if not is_ipv4(left):
        raise ValueError("起始 IPv4 格式不正確，例：192.168.1.1-254")
    lo_parts = left.split(".")
    prefix3 = ".".join(lo_parts[:3])
    start_octet = int(lo_parts[3])

    if re.fullmatch(r"\d{1,3}", right):
        if len(right) > 1 and right.startswith("0"):
            raise ValueError("結束尾段格式不正確（不可含前導零）")
        end_octet = int(right)
        if not (0 <= end_octet <= 255):
            raise ValueError("結束尾段超出範圍（0–255）")
    elif is_ipv4(right):
        hi_parts = right.split(".")
        if hi_parts[:3] != lo_parts[:3]:
            raise ValueError("禁止跨 C 網段掃描：起迄 IP 的前三段必須相同（最多 255 個 IP）")
        end_octet = int(hi_parts[3])
    else:
        raise ValueError("結束範圍格式不正確，例：192.168.1.1-254 或 192.168.1.1-192.168.1.254")

    if start_octet > end_octet:
        raise ValueError("起始 IP 不可大於結束 IP")
    total = end_octet - start_octet + 1
    if total > MAX_SWEEP_IPS:
        raise ValueError(f"單次最多僅允許掃描 {MAX_SWEEP_IPS} 個 IP 位址（目前為 {total} 個）")
    return [f"{prefix3}.{oct4}" for oct4 in range(start_octet, end_octet + 1)]


def is_ipv6_ndp_target(text: str) -> bool:
    """判斷輸入是否為 IPv6 同網段鄰居探索目標（ff02::1 或 ndp）。"""
    t = (text or "").strip().lower()
    if not t:
        return False
    if t in {"ndp", "ff02::1"}:
        return True
    if t.startswith("ff02::1%"):
        return True
    if is_ipv6(t, allow_zone=True):
        base = t.split("%", 1)[0].strip("[]")
        return normalize_ipv6(base) == "ff02::1"
    return False


def validate_ping_target(text: str) -> Optional[str]:
    """驗證 Ping 目標：支援單一 IPv4 / IPv6 / 主機名稱、單一 IPv4 C 網段範圍，或 ff02::1（IPv6 NDP 鄰居探索）。"""
    t = (text or "").strip()
    if not t:
        return "請輸入目標 IP、主機名稱或 C 網段範圍"
    if is_ipv6_ndp_target(t):
        return None
    if is_ping_range(t):
        try:
            parse_ping_range(t)
            return None
        except ValueError as exc:
            return str(exc)
    return validate_host(t)
