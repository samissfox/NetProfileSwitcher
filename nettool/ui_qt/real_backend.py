# -*- coding: utf-8 -*-
"""把現有的 nettool.network / config_store 接到 PyQt 介面。只做資料轉換。"""
from __future__ import annotations

from nettool.config_store import ConfigError, config_file, load_config, save_config
from nettool.matcher import snapshot_matches
from nettool.models import AdapterSnapshot, AppConfig, Profile
from nettool.network import (
    NetworkError,
    apply_profile as _apply_profile,
    list_adapters as _list_adapters,
    list_adapters_and_read as _list_adapters_and_read,
    read_adapter as _read_adapter,
    restore_dhcp as _restore_dhcp,
)

from .backend_interface import BackendError, NetworkBackend, normalize_config


def _call(fn):
    try:
        return fn()
    except BackendError:
        raise
    except NetworkError as exc:
        raise BackendError(str(exc)) from exc


def _status_dict(snapshot: AdapterSnapshot) -> dict:
    dns = list(snapshot.dns_servers or [])
    dns6 = list(snapshot.ipv6_dns_servers or [])
    if snapshot.vlan_supported:
        vlan_id = 0 if snapshot.vlan_id is None else int(snapshot.vlan_id)
    else:
        vlan_id = None
    return {
        "adapter_name": snapshot.name,
        "description": snapshot.description,
        "connected": snapshot.status == "Up",
        "dhcp_enabled": bool(snapshot.dhcp_enabled),
        "ip_address": snapshot.ip_address or "",
        "subnet_mask": snapshot.subnet_mask or "",
        "gateway": snapshot.gateway or "",
        "dns_dhcp": bool(snapshot.dns_dhcp),
        "dns_primary": dns[0] if dns else "",
        "dns_secondary": dns[1] if len(dns) > 1 else "",
        "vlan_id": vlan_id,
        "ipv6_dhcp_enabled": bool(snapshot.ipv6_dhcp_enabled),
        "ipv6_address": snapshot.ipv6_address or "",
        "ipv6_link_local": snapshot.ipv6_link_local or "",
        "ipv6_prefix": int(snapshot.ipv6_prefix or 0),
        "ipv6_gateway": snapshot.ipv6_gateway or "",
        "ipv6_dns_dhcp": bool(snapshot.ipv6_dns_dhcp),
        "ipv6_dns_primary": dns6[0] if dns6 else "",
        "ipv6_dns_secondary": dns6[1] if len(dns6) > 1 else "",
    }


def _snapshot_from_status(status: dict) -> AdapterSnapshot:
    dns_servers = [
        x
        for x in (
            (status.get("dns_primary") or "").strip(),
            (status.get("dns_secondary") or "").strip(),
        )
        if x
    ]
    dns6_servers = [
        x
        for x in (
            (status.get("ipv6_dns_primary") or "").strip(),
            (status.get("ipv6_dns_secondary") or "").strip(),
        )
        if x
    ]
    vlan_raw = status.get("vlan_id")
    vlan_supported = vlan_raw is not None
    vlan_id = int(vlan_raw) if vlan_supported else None
    return AdapterSnapshot(
        name=(status.get("adapter_name") or "").strip(),
        description=(status.get("description") or "").strip(),
        status="Up" if status.get("connected", True) else "Disconnected",
        mac="",
        dhcp_enabled=bool(status.get("dhcp_enabled")),
        ip_address=(status.get("ip_address") or "").strip(),
        subnet_mask=(status.get("subnet_mask") or "").strip(),
        gateway=(status.get("gateway") or "").strip(),
        dns_dhcp=bool(status.get("dns_dhcp", False)),
        dns_servers=dns_servers,
        vlan_supported=vlan_supported,
        vlan_id=vlan_id,
        ipv6_dhcp_enabled=bool(status.get("ipv6_dhcp_enabled", True)),
        ipv6_address=(status.get("ipv6_address") or "").strip(),
        ipv6_link_local=(status.get("ipv6_link_local") or "").strip(),
        ipv6_prefix=int(status.get("ipv6_prefix") or 0),
        ipv6_gateway=(status.get("ipv6_gateway") or "").strip(),
        ipv6_dns_dhcp=bool(status.get("ipv6_dns_dhcp", True)),
        ipv6_dns_servers=dns6_servers,
    )


class NettoolBackend(NetworkBackend):
    def list_adapters(self):
        rows = _call(_list_adapters)
        return [
            {
                "name": row.name,
                "description": row.description,
                "connected": row.status == "Up",
            }
            for row in rows
        ]

    def get_status(self, adapter_name):
        name = (adapter_name or "").strip()
        if not name:
            raise BackendError("沒有可讀取的網卡。請先按「重新讀取」。")
        return _status_dict(_call(lambda: _read_adapter(name)))

    def refresh_state(self, preferred_adapters=()):
        rows, snapshot = _call(lambda: _list_adapters_and_read(preferred_adapters))
        adapters = [
            {
                "name": row.name,
                "description": row.description,
                "connected": row.status == "Up",
            }
            for row in rows
        ]
        status = _status_dict(snapshot) if snapshot is not None else {}
        return adapters, status

    def apply_profile(self, profile):
        try:
            model = Profile.from_dict(profile)
        except (TypeError, ValueError) as exc:
            raise BackendError(f"組別內容不正確：{exc}") from exc
        result = _call(lambda: _apply_profile(model))
        return {
            "ok": True,
            "warnings": list(result.warnings),
            "status": _status_dict(result.snapshot),
        }

    def restore_dhcp(self, adapter_name):
        result = _call(lambda: _restore_dhcp(adapter_name))
        return {
            "ok": True,
            "warnings": list(result.warnings),
            "status": _status_dict(result.snapshot),
        }

    def detect_active_profile(self, status, profiles, last_active_id=None):
        if not status or (not status.get("connected", True) and not status.get("ip_address")):
            return None
        snapshot = _snapshot_from_status(status)
        if not snapshot.name:
            return None
        first_match = None
        for item in profiles[:6]:
            try:
                model = Profile.from_dict(item)
            except (TypeError, ValueError):
                continue
            if snapshot_matches(snapshot, model):
                if model.id == last_active_id:
                    return model.id
                if first_match is None:
                    first_match = model.id
        return first_match

    def load_config(self):
        self.config_path = str(config_file())
        try:
            model = load_config()
        except ConfigError as exc:
            raise BackendError(str(exc)) from exc
        return normalize_config(model.to_dict())

    def save_config(self, cfg):
        try:
            model = AppConfig.from_dict(normalize_config(cfg))
        except (TypeError, ValueError) as exc:
            raise BackendError(f"設定內容不正確：{exc}") from exc
        try:
            save_config(model)
        except OSError as exc:
            raise BackendError(f"無法寫入設定檔：{exc}") from exc
        self.config_path = str(config_file())


def create_backend() -> NetworkBackend:
    return NettoolBackend()
