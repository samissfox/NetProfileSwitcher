"""把網卡實際狀態與 6 組設定比對，找出目前套用的組別。"""

from __future__ import annotations

from .models import AdapterSnapshot, Profile
from .validators import is_ipv4, normalize_mask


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


def _actual_vlan(snapshot: AdapterSnapshot) -> int | None:
    if not snapshot.vlan_supported:
        return None
    if snapshot.vlan_id is None:
        return 0
    return int(snapshot.vlan_id)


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
