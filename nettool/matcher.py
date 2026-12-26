"""把網卡實際狀態與 6 組設定比對，找出目前套用的組別。"""

from __future__ import annotations

from .models import AdapterSnapshot, Profile
from .validators import is_ipv4, normalize_ipv6, normalize_mask


def _ip(value: str) -> str:
    text = (value or "").strip()
    if not text or not is_ipv4(text):
        return text
    return text


def _mask(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    return normalize_mask(text) or text


def _dns_list(profile: Profile) -> list[str]:
    values = []
    primary = _ip(profile.dns_primary)
    secondary = _ip(profile.dns_secondary)
    if primary:
        values.append(primary)
    if secondary:
        values.append(secondary)
    return values


def _ip6(value: str) -> str:
    text = (value or "").strip()
    if not text:
        return ""
    return normalize_ipv6(text)


def _dns6_list(profile: Profile) -> list[str]:
    values = []
    p1 = _ip6(profile.ipv6_dns_primary)
    p2 = _ip6(profile.ipv6_dns_secondary)
    if p1:
        values.append(p1)
    if p2:
        values.append(p2)
    return values
def _actual_vlan(snapshot: AdapterSnapshot) -> int | None:
    if not snapshot.vlan_supported:
        return None
    if snapshot.vlan_id is None:
        return 0
    return int(snapshot.vlan_id)


def _ipv6_matches(snapshot: AdapterSnapshot, profile: Profile) -> bool:
    mode = (profile.ipv6_mode or "keep").strip().lower()
    if mode == "auto":
        if not snapshot.ipv6_dhcp_enabled:
            return False
    elif mode == "static":
        if snapshot.ipv6_dhcp_enabled:
            return False
        if _ip6(snapshot.ipv6_address) != _ip6(profile.ipv6_address):
            return False
        if int(snapshot.ipv6_prefix or 0) != int(profile.ipv6_prefix or 64):
            return False
        if _ip6(snapshot.ipv6_gateway) != _ip6(profile.ipv6_gateway):
            return False

    dns_mode = (profile.ipv6_dns_mode or "keep").strip().lower()
    if dns_mode == "auto":
        if not snapshot.ipv6_dns_dhcp:
            return False
    elif dns_mode == "static":
        expected = _dns6_list(profile)
        actual = [_ip6(item) for item in (snapshot.ipv6_dns_servers or []) if item.strip()]
        if not expected:
            if not snapshot.ipv6_dns_dhcp and actual:
                return False
        elif snapshot.ipv6_dns_dhcp or actual != expected:
            return False
    return True


def snapshot_matches(snapshot: AdapterSnapshot, profile: Profile, ignore_vlan: bool = False) -> bool:
    if snapshot.name.casefold() != profile.adapter_name.strip().casefold():
        return False

    if profile.dhcp_enabled != snapshot.dhcp_enabled:
        return False

    if not profile.dhcp_enabled:
        if _ip(snapshot.ip_address) != _ip(profile.ip_address):
            return False
        if _mask(snapshot.subnet_mask) != _mask(profile.subnet_mask):
            return False
        if _ip(snapshot.gateway) != _ip(profile.gateway):
            return False

    expected_dns = _dns_list(profile)
    actual_dns = [_ip(item) for item in snapshot.dns_servers if item.strip()]
    if profile.dns_dhcp:
        if not snapshot.dns_dhcp:
            return False
    elif not expected_dns:
        # 固定 DNS 但兩個位址都空白，代表沒有靜態 DNS。
        if not snapshot.dns_dhcp and actual_dns:
            return False
    else:
        if snapshot.dns_dhcp or actual_dns != expected_dns:
            return False

    if not _ipv6_matches(snapshot, profile):
        return False

    if ignore_vlan:
        return True

    profile_vlan = int(profile.vlan_id or 0)
    actual_vlan = _actual_vlan(snapshot)
    if profile_vlan == 0:
        return actual_vlan in (None, 0)
    return actual_vlan == profile_vlan


def mismatch_reasons(
    snapshot: AdapterSnapshot,
    profile: Profile,
    ignore_vlan: bool = False,
) -> list[str]:
    reasons: list[str] = []
    if snapshot.name.casefold() != profile.adapter_name.strip().casefold():
        reasons.append(f"網卡是 {snapshot.name}")

    if profile.dhcp_enabled != snapshot.dhcp_enabled:
        actual_mode = "DHCP" if snapshot.dhcp_enabled else "固定 IP"
        reasons.append(f"IP 模式是{actual_mode}")
    elif not profile.dhcp_enabled:
        if _ip(snapshot.ip_address) != _ip(profile.ip_address):
            reasons.append(f"IPv4 預期 {profile.ip_address or '未設定'}，實際 {snapshot.ip_address or '未設定'}")
        if _mask(snapshot.subnet_mask) != _mask(profile.subnet_mask):
            reasons.append(f"遮罩預期 {profile.subnet_mask or '未設定'}，實際 {snapshot.subnet_mask or '未設定'}")
        if _ip(snapshot.gateway) != _ip(profile.gateway):
            reasons.append(f"閘道預期 {profile.gateway or '未設定'}，實際 {snapshot.gateway or '未設定'}")

    expected_dns = _dns_list(profile)
    actual_dns = [_ip(item) for item in snapshot.dns_servers if item.strip()]
    if profile.dns_dhcp:
        if not snapshot.dns_dhcp:
            shown = " / ".join(actual_dns) if actual_dns else "未設定"
            reasons.append(f"DNS 預期自動取得，實際為固定 {shown}")
    elif not expected_dns:
        if not snapshot.dns_dhcp and actual_dns:
            reasons.append("DNS 預期空白，實際仍有固定 DNS")
    elif snapshot.dns_dhcp or actual_dns != expected_dns:
        expected = " / ".join(expected_dns) if expected_dns else "未設定"
        if snapshot.dns_dhcp:
            actual = "自動取得"
            if actual_dns:
                actual += "（" + " / ".join(actual_dns) + "）"
        else:
            actual = " / ".join(actual_dns) if actual_dns else "未設定"
        reasons.append(f"DNS 預期 {expected}，實際 {actual}")

    ipv6_mode = (profile.ipv6_mode or "keep").strip().lower()
    if ipv6_mode == "auto":
        if not snapshot.ipv6_dhcp_enabled:
            reasons.append("IPv6 模式預期自動取得，實際為固定靜態")
    elif ipv6_mode == "static":
        if snapshot.ipv6_dhcp_enabled:
            reasons.append("IPv6 模式預期固定靜態，實際為自動取得")
        else:
            if _ip6(snapshot.ipv6_address) != _ip6(profile.ipv6_address):
                reasons.append(f"IPv6 預期 {profile.ipv6_address or '未設定'}，實際 {snapshot.ipv6_address or '未設定'}")
            if int(snapshot.ipv6_prefix or 0) != int(profile.ipv6_prefix or 64):
                reasons.append(f"IPv6 前置預期 /{profile.ipv6_prefix}，實際 /{snapshot.ipv6_prefix or 0}")
            if _ip6(snapshot.ipv6_gateway) != _ip6(profile.ipv6_gateway):
                reasons.append(f"IPv6 閘道預期 {profile.ipv6_gateway or '未設定'}，實際 {snapshot.ipv6_gateway or '未設定'}")

    ipv6_dns_mode = (profile.ipv6_dns_mode or "keep").strip().lower()
    if ipv6_dns_mode == "auto":
        if not snapshot.ipv6_dns_dhcp:
            reasons.append("IPv6 DNS 預期自動取得，實際為固定")
    elif ipv6_dns_mode == "static":
        expected6 = _dns6_list(profile)
        actual6 = [_ip6(item) for item in (snapshot.ipv6_dns_servers or []) if item.strip()]
        if not expected6:
            if not snapshot.ipv6_dns_dhcp and actual6:
                reasons.append("IPv6 DNS 預期空白，實際仍有固定 DNS")
        elif snapshot.ipv6_dns_dhcp or actual6 != expected6:
            exp_s = " / ".join(expected6)
            act_s = "自動取得" if snapshot.ipv6_dns_dhcp else (" / ".join(actual6) or "未設定")
            reasons.append(f"IPv6 DNS 預期 {exp_s}，實際 {act_s}")

    if not ignore_vlan:
        profile_vlan = int(profile.vlan_id or 0)
        actual_vlan = _actual_vlan(snapshot)
        vlan_ok = actual_vlan in (None, 0) if profile_vlan == 0 else actual_vlan == profile_vlan
        if not vlan_ok:
            if actual_vlan is None:
                reasons.append(f"VLAN 預期 {profile_vlan}，此網卡不支援 VLAN ID")
            else:
                reasons.append(f"VLAN 預期 {profile_vlan}，實際 {actual_vlan}")

    return reasons


def find_active_profile(
    profiles: list[Profile],
    snapshots: dict[str, AdapterSnapshot],
    preferred_id: int | None,
) -> Profile | None:
    first_match: Profile | None = None
    for profile in profiles:
        snapshot = snapshots.get(profile.adapter_name.strip().casefold())
        if snapshot and snapshot_matches(snapshot, profile):
            if profile.id == preferred_id:
                return profile
            if first_match is None:
                first_match = profile
    return first_match
