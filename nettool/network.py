"""讀取與套用 Windows 網卡的 IP、DNS 與 VLAN。"""

from __future__ import annotations

import base64
import ctypes
from functools import lru_cache
import json
import os
import re
import subprocess
import sys
import tempfile
import time
from dataclasses import dataclass

import nettool_core

from .applog import get_logger
from .matcher import mismatch_reasons, snapshot_matches
from .models import AdapterInfo, AdapterSnapshot, Profile
from .validators import canonical_mask, is_ipv4, is_ipv6, is_netmask, normalize_ipv6, normalize_mask, prefix_to_mask, validate_profile

log = get_logger()

CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
_BEGIN = "___NETTOOL_JSON_BEGIN___"
_END = "___NETTOOL_JSON_END___"
_ADAPTER_NOT_FOUND_PREFIX = "ADAPTER_NOT_FOUND:"
_MAX_ENCODED_CMD_LEN = 24000
VLAN_UNSUPPORTED_MESSAGE = "目標網卡驅動程式不支援 VLAN ID 設定，但已成功套用 IP 與 DNS 設定。"


class NetworkError(Exception):
    """網卡指令失敗。訊息可以直接顯示給使用者。"""


class AdapterNotFoundError(NetworkError):
    def __init__(self, name: str) -> None:
        shown = name or "(空白)"
        super().__init__(f"找不到網卡「{shown}」。請確認名稱，或到組別設定重新選擇。")


class VlanNotSupportedError(NetworkError):
    def __init__(self) -> None:
        super().__init__(VLAN_UNSUPPORTED_MESSAGE)


@dataclass
class ApplyResult:
    snapshot: AdapterSnapshot
    warnings: list[str]
    vlan_unsupported: bool = False


_PS_COMMON = r"""
$ProgressPreference = 'SilentlyContinue'
$WarningPreference = 'SilentlyContinue'
$ConfirmPreference = 'None'
$ErrorActionPreference = 'Stop'
$utf8 = New-Object System.Text.UTF8Encoding $false
$OutputEncoding = $utf8
[Console]::OutputEncoding = $utf8

function ConvertTo-JsonArray {
    param($Items)
    if ($null -eq $Items) { return '[]' }
    $arr = @($Items)
    if ($arr.Count -eq 0) { return '[]' }
    $json = ConvertTo-Json -InputObject $arr -Compress -Depth 6
    if ($arr.Count -eq 1 -and -not $json.TrimStart().StartsWith('[')) {
        return '[' + $json + ']'
    }
    return $json
}

function Convert-PrefixToMask {
    param([int]$Prefix)
    if ($Prefix -lt 0) { $Prefix = 0 }
    if ($Prefix -gt 32) { $Prefix = 32 }
    $bits = ('1' * $Prefix).PadRight(32, '0')
    $octets = @()
    for ($i = 0; $i -lt 32; $i += 8) {
        $octets += [Convert]::ToInt32($bits.Substring($i, 8), 2)
    }
    return ($octets -join '.')
}

function Get-VlanInfo {
    param([string]$Name)
    $info = [pscustomobject]@{
        supported = $false
        vlan_id = 0
        keyword = ''
        display_name = ''
    }
    $escaped = [System.Management.Automation.WildcardPattern]::Escape($Name)
    $props = @(Get-NetAdapterAdvancedProperty -Name $escaped -ErrorAction SilentlyContinue | Where-Object { $_ })
    $candidates = @($props | Where-Object {
        ([string]$_.RegistryKeyword -match '(?i)vlan') -or ([string]$_.DisplayName -match '(?i)vlan')
    })
    if ($candidates.Count -eq 0) { return $info }
    $preferred = $candidates | Where-Object {
        $dn = [string]$_.DisplayName
        $kw = [string]$_.RegistryKeyword
        ($dn -match '(?i)^\s*vlan\s*id\s*$') -or ($kw -match '(?i)^\*?vlanid$')
    } | Select-Object -First 1
    if (-not $preferred) {
        $preferred = $candidates | Where-Object {
            ([string]$_.DisplayName -notmatch '(?i)priority') -and ([string]$_.RegistryKeyword -notmatch '(?i)priority')
        } | Select-Object -First 1
    }
    if (-not $preferred) { $preferred = $candidates | Select-Object -First 1 }
    $info.supported = $true
    $info.keyword = [string]$preferred.RegistryKeyword
    $info.display_name = [string]$preferred.DisplayName
    $raw = [string]$preferred.RegistryValue
    if ([string]::IsNullOrWhiteSpace($raw)) { $raw = [string]$preferred.DisplayValue }
    $text = $raw.Trim()
    if ($text -match '(?i)disable|none|off|untagged') {
        $info.vlan_id = 0
    } elseif ($text -match '(\d+)') {
        $info.vlan_id = [int]$Matches[1]
    } else {
        $info.vlan_id = 0
    }
    return $info
}

function Find-NetAdapterExact {
    param([string]$Name)
    $escaped = [System.Management.Automation.WildcardPattern]::Escape($Name)
    $adapter = @(Get-NetAdapter -Name $escaped -ErrorAction SilentlyContinue | Where-Object { $_ }) | Select-Object -First 1
    if (-not $adapter) {
        $adapter = Get-NetAdapter | Where-Object { $_.Name -eq $Name } | Select-Object -First 1
    }
    return $adapter
}

function Get-AdapterSnapshot {
    param(
        [string]$Name = '',
        $Adapter = $null
    )
    if ($null -eq $Adapter) {
        $Adapter = Find-NetAdapterExact -Name $Name
    }
    if (-not $Adapter) { throw ('ADAPTER_NOT_FOUND:' + $Name) }
    $adapter = $Adapter

    $ipif = @(Get-NetIPInterface -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_ }) | Select-Object -First 1
    $dhcpText = ''
    if ($ipif) { $dhcpText = [string]$ipif.Dhcp }
    $dhcp = ($dhcpText -eq 'Enabled' -or $dhcpText -eq '1')

    $picked = @(Get-NetIPAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue |
        Where-Object { $_ -and $_.PrefixOrigin -ne 'WellKnown' } |
        Sort-Object @{ Expression = { [bool]$_.SkipAsSource } }, IPAddress) | Select-Object -First 1
    $ip = ''
    $mask = ''
    if ($picked) {
        $ip = [string]$picked.IPAddress
        $mask = Convert-PrefixToMask ([int]$picked.PrefixLength)
    }

    $route = @(Get-NetRoute -InterfaceIndex $adapter.ifIndex -DestinationPrefix '0.0.0.0/0' -ErrorAction SilentlyContinue |
        Where-Object { $_ } |
        Sort-Object RouteMetric, InterfaceMetric) | Select-Object -First 1
    $gw = ''
    if ($route -and $route.NextHop -and [string]$route.NextHop -ne '0.0.0.0') {
        $gw = [string]$route.NextHop
    }

    $guid = [string]$adapter.InterfaceGuid
    if ($guid -and $guid -notmatch '^\{') { $guid = '{' + $guid + '}' }
    $nameServer = ''
    if ($guid) {
        $regPath = "HKLM:\SYSTEM\CurrentControlSet\Services\Tcpip\Parameters\Interfaces\$guid"
        try {
            $reg = Get-ItemProperty -Path $regPath -ErrorAction Stop
            if ($null -ne $reg.NameServer) { $nameServer = [string]$reg.NameServer }
        } catch {
            $nameServer = ''
        }
    }
    $dnsDhcp = [string]::IsNullOrWhiteSpace($nameServer)
    $dnsList = @()
    if (-not $dnsDhcp) {
        $dnsList = @($nameServer -split '[,\s;]+' | Where-Object { $_ -match '^\d{1,3}(\.\d{1,3}){3}$' })
    } else {
        $dnsObj = @(Get-DnsClientServerAddress -InterfaceIndex $adapter.ifIndex -AddressFamily IPv4 -ErrorAction SilentlyContinue | Where-Object { $_ }) | Select-Object -First 1
        if ($dnsObj -and $dnsObj.ServerAddresses) {
            $dnsList = @($dnsObj.ServerAddresses | Where-Object { $_ -match '^\d{1,3}(\.\d{1,3}){3}$' })
        }
    }

    $vlan = Get-VlanInfo -Name $adapter.Name
    $vlanOut = -1
    if ($vlan.supported) { $vlanOut = [int]$vlan.vlan_id }
    [pscustomobject]@{
        name = [string]$adapter.Name
        description = [string]$adapter.InterfaceDescription
        status = [string]$adapter.Status
        mac = [string]$adapter.MacAddress
        dhcp_enabled = [bool]$dhcp
        ip_address = $ip
        subnet_mask = $mask
        gateway = $gw
        dns_dhcp = [bool]$dnsDhcp
        dns_servers = ((@($dnsList) | ForEach-Object { [string]$_ }) -join '|')
        vlan_supported = [bool]$vlan.supported
        vlan_id = [int]$vlanOut
    }
}
"""

_LIST_BODY = r"""
$items = @(Get-NetAdapter | Where-Object { $_ -and [string]$_.Status -ne 'Not Present' })
$rows = @()
foreach ($a in $items) {
    $hw = $false
    if ($a.PSObject.Properties.Name -contains 'HardwareInterface') {
        $hw = [bool]$a.HardwareInterface
    }
    $rows += [pscustomobject]@{
        name = [string]$a.Name
        description = [string]$a.InterfaceDescription
        status = [string]$a.Status
        mac = [string]$a.MacAddress
        if_index = [int]$a.ifIndex
        hardware = [bool]$hw
    }
}
Write-Output '___NETTOOL_JSON_BEGIN___'
Write-Output (ConvertTo-JsonArray $rows)
Write-Output '___NETTOOL_JSON_END___'
"""

_LIST_AND_READ_BODY = r"""
$preferred = @(__PREFERRED__)
$items = @(Get-NetAdapter | Where-Object { $_ -and [string]$_.Status -ne 'Not Present' })
$rows = @()
foreach ($a in $items) {
    $hw = $false
    if ($a.PSObject.Properties.Name -contains 'HardwareInterface') {
        $hw = [bool]$a.HardwareInterface
    }
    $rows += [pscustomobject]@{
        name = [string]$a.Name
        description = [string]$a.InterfaceDescription
        status = [string]$a.Status
        mac = [string]$a.MacAddress
        if_index = [int]$a.ifIndex
        hardware = [bool]$hw
    }
}
$picked = $null
foreach ($want in $preferred) {
    if ([string]::IsNullOrWhiteSpace($want)) { continue }
    $found = $items | Where-Object { [string]$_.Name -eq $want } | Select-Object -First 1
    if ($found) { $picked = $found; break }
}
if (-not $picked) {
    $picked = $items | Where-Object { [string]$_.Status -eq 'Up' } | Select-Object -First 1
}
if (-not $picked -and $items.Count -gt 0) {
    $picked = $items[0]
}
$snap = $null
if ($picked) {
    $snap = Get-AdapterSnapshot -Adapter $picked
}
$out = [pscustomobject]@{
    adapters = $rows
    snapshot = $snap
}
Write-Output '___NETTOOL_JSON_BEGIN___'
Write-Output (ConvertTo-Json -InputObject $out -Compress -Depth 8)
Write-Output '___NETTOOL_JSON_END___'
"""

_READ_BODY = r"""
$name = __NAME__
$snap = Get-AdapterSnapshot -Name $name
Write-Output '___NETTOOL_JSON_BEGIN___'
Write-Output (ConvertTo-Json -InputObject $snap -Compress -Depth 6)
Write-Output '___NETTOOL_JSON_END___'
"""

_STATUS_BODY = r"""
$name = __NAME__
$adapter = Find-NetAdapterExact -Name $name
if (-not $adapter) { throw ('ADAPTER_NOT_FOUND:' + $name) }
Write-Output '___NETTOOL_JSON_BEGIN___'
Write-Output ([string]$adapter.Status)
Write-Output '___NETTOOL_JSON_END___'
"""

_WAIT_READY_BODY = r"""
$name = __NAME__
$timeoutMs = __TIMEOUT_MS__
Start-Sleep -Milliseconds 2000
$sw = [System.Diagnostics.Stopwatch]::StartNew()
$previous = ''
$latest = ''
while ($sw.ElapsedMilliseconds -lt $timeoutMs) {
    $adapter = Find-NetAdapterExact -Name $name
    if ($adapter) {
        $latest = ([string]$adapter.Status).Trim()
    } else {
        $latest = ''
    }
    if (($latest -eq 'Up' -or $latest -eq 'Disconnected') -and $latest -eq $previous) {
        break
    }
    $previous = $latest
    Start-Sleep -Milliseconds 600
}
Write-Output '___NETTOOL_JSON_BEGIN___'
Write-Output $latest
Write-Output '___NETTOOL_JSON_END___'
"""

_SET_VLAN_BODY = r"""
$name = __NAME__
$vlan = __VLAN__
$adapter = Find-NetAdapterExact -Name $name
if (-not $adapter) { throw ('ADAPTER_NOT_FOUND:' + $name) }
$info = Get-VlanInfo -Name $adapter.Name
if (-not $info.supported) {
    if ($vlan -eq 0) { return }
    throw 'VLAN_UNSUPPORTED'
}
$escaped = [System.Management.Automation.WildcardPattern]::Escape([string]$adapter.Name)
$kw = [string]$info.keyword
$dn = [string]$info.display_name
try {
    Set-NetAdapterAdvancedProperty -Name $escaped -RegistryKeyword $kw -RegistryValue ([string]$vlan) -ErrorAction Stop | Out-Null
    return
} catch {
    $first = $_.Exception.Message
}
try {
    Set-NetAdapterAdvancedProperty -Name $escaped -DisplayName $dn -DisplayValue ([string]$vlan) -ErrorAction Stop | Out-Null
    return
} catch {
    throw ('VLAN_FAIL ' + $first + ' | ' + $_.Exception.Message)
}
"""


def _startupinfo() -> subprocess.STARTUPINFO:
    info = subprocess.STARTUPINFO()
    info.dwFlags |= subprocess.STARTF_USESHOWWINDOW
    info.wShowWindow = 0
    return info


@lru_cache(maxsize=1)
def _oem_encoding() -> str:
    try:
        return f"cp{ctypes.windll.kernel32.GetOEMCP()}"
    except (AttributeError, OSError):
        return "mbcs"


def _decode_ps(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    # Windows PowerShell 5.1 在重新導向時常常直接輸出 UTF-16 LE，而且沒有 BOM。
    if data.count(b"\x00") > max(1, len(data) // 4):
        return data.decode("utf-16-le", errors="replace")
    for encoding in ("utf-8-sig", "utf-8"):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode(_oem_encoding(), errors="replace")


def _decode_oem(data: bytes) -> str:
    if not data:
        return ""
    return data.decode(_oem_encoding(), errors="replace")


def _friendly(text: str) -> str:
    cleaned = " ".join(line.strip() for line in text.splitlines() if line.strip())
    if len(cleaned) > 700:
        cleaned = cleaned[:700] + "…"
    lowered = cleaned.lower()
    if any(
        token in lowered or token in cleaned
        for token in (
            "requires elevation",
            "access is denied",
            "error: 5",
            "存取被拒",
            "拒絕存取",
            "需要提升",
            "要求的作業需要提升",
        )
    ):
        return "沒有系統管理員權限，無法修改網卡設定。請允許 UAC 提權後再試一次。"
    if "Get-NetAdapter" in cleaned and (
        "not recognized" in lowered or "無法辨識" in cleaned or "is not recognized" in lowered
    ):
        return "這個 Windows 無法使用 Get-NetAdapter，請確認網路元件已安裝。"
    return cleaned


def _ps_literal(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _wrap(body: str) -> str:
    return (
        _PS_COMMON
        + "\ntry {\n"
        + body
        + "\n} catch {\n"
        + "  [Console]::Error.WriteLine($_.Exception.Message)\n"
        + "  exit 1\n"
        + "}\n"
    )


def _run_powershell(script: str, timeout: float) -> tuple[int, str, str]:
    encoded = base64.b64encode(script.encode("utf-16-le")).decode("ascii")
    path = ""
    try:
        if len(encoded) <= _MAX_ENCODED_CMD_LEN:
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-OutputFormat",
                "Text",
                "-EncodedCommand",
                encoded,
            ]
        else:
            handle, path = tempfile.mkstemp(prefix="nettool_", suffix=".ps1")
            os.close(handle)
            with open(path, "w", encoding="utf-8-sig", newline="\r\n") as file:
                file.write(script)
            cmd = [
                "powershell.exe",
                "-NoProfile",
                "-NonInteractive",
                "-ExecutionPolicy",
                "Bypass",
                "-File",
                path,
            ]
        proc = subprocess.Popen(
            cmd,
            stdout=subprocess.PIPE,
            stderr=subprocess.PIPE,
            stdin=subprocess.DEVNULL,
            creationflags=CREATE_NO_WINDOW,
            startupinfo=_startupinfo(),
        )
        try:
            stdout, stderr = proc.communicate(timeout=timeout)
        except subprocess.TimeoutExpired as exc:
            proc.kill()
            proc.communicate()
            raise NetworkError("系統指令逾時。網卡可能仍在重設，請稍後按「重新讀取狀態」。") from exc
        return proc.returncode or 0, _decode_ps(stdout or b""), _decode_ps(stderr or b"")
    except FileNotFoundError as exc:
        raise NetworkError("找不到 powershell.exe。") from exc
    finally:
        if path:
            try:
                os.remove(path)
            except OSError:
                pass


def _extract(text: str) -> str:
    start = text.find(_BEGIN)
    end = text.rfind(_END)
    if start < 0 or end < 0 or end <= start:
        log.error("unparsed powershell output: %s", text[:1500])
        raise NetworkError("無法解析 Windows 回傳的網卡資料。")
    return text[start + len(_BEGIN) : end].strip()


def _raise_if_not_found(text: str) -> None:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith(_ADAPTER_NOT_FOUND_PREFIX):
            missing = stripped[len(_ADAPTER_NOT_FOUND_PREFIX) :].strip()
            raise AdapterNotFoundError(missing)


def _payload(body: str, timeout: float) -> str:
    code, stdout, stderr = _run_powershell(_wrap(body), timeout)
    if code != 0:
        raw_err = (stderr or stdout).strip()
        _raise_if_not_found(raw_err)
        detail = _friendly(raw_err)
        raise NetworkError(detail or f"PowerShell 失敗（代碼 {code}）")
    return _extract(stdout)


def _payload_json(body: str, timeout: float):
    payload = _payload(body, timeout)
    try:
        return json.loads(payload)
    except json.JSONDecodeError as exc:
        log.error("bad adapter json: %s", payload[:1500])
        raise NetworkError("無法解析 Windows 回傳的網卡資料。") from exc


def _as_bool(value: object) -> bool:
    if isinstance(value, bool):
        return value
    if isinstance(value, str):
        return value.strip().lower() == "true"
    return bool(value)


def _snapshot_from_json(data: object) -> AdapterSnapshot:
    if not isinstance(data, dict):
        raise NetworkError("網卡資料格式不正確。")
    raw_dns = data.get("dns_servers") or ""
    if isinstance(raw_dns, list):
        servers = [str(item).strip() for item in raw_dns if str(item).strip()]
    else:
        servers = [part.strip() for part in str(raw_dns).split("|") if part.strip()]
    supported = _as_bool(data.get("vlan_supported"))
    vlan_id: int | None = None
    if supported:
        try:
            parsed = int(data.get("vlan_id"))
        except (TypeError, ValueError):
            parsed = 0
        vlan_id = 0 if parsed < 0 else parsed
    return AdapterSnapshot(
        name=str(data.get("name") or "").strip(),
        description=str(data.get("description") or "").strip(),
        status=str(data.get("status") or "").strip(),
        mac=str(data.get("mac") or "").strip(),
        dhcp_enabled=_as_bool(data.get("dhcp_enabled")),
        ip_address=str(data.get("ip_address") or "").strip(),
        subnet_mask=str(data.get("subnet_mask") or "").strip(),
        gateway=str(data.get("gateway") or "").strip(),
        dns_dhcp=_as_bool(data.get("dns_dhcp")),
        dns_servers=servers,
        vlan_supported=supported,
        vlan_id=vlan_id,
    )


def _adapters_from_json(raw: object) -> list[AdapterInfo]:
    if raw is None:
        return []
    items = raw if isinstance(raw, list) else [raw]
    adapters: list[AdapterInfo] = []
    for item in items:
        if not isinstance(item, dict):
            continue
        name = str(item.get("name") or "").strip()
        if not name:
            continue
        adapters.append(
            AdapterInfo(
                name=name,
                description=str(item.get("description") or "").strip(),
                status=str(item.get("status") or "").strip(),
                mac=str(item.get("mac") or "").strip(),
                if_index=int(item.get("if_index") or 0),
                hardware=_as_bool(item.get("hardware")),
            )
        )
    adapters.sort(key=lambda adapter: (not adapter.hardware, adapter.name.casefold()))
    return adapters


# ---------------------------------------------------------------------------
# 原生 Win32 API（由 Rust nettool_core 呼叫 GetAdaptersAddresses + Registry，< 2ms）
# ---------------------------------------------------------------------------
def _win32_query_all() -> tuple[list[AdapterInfo], dict[str, AdapterSnapshot]]:
    """透過 Rust nettool_core 原生 Win32 API 一次取得所有網卡資訊與快照（< 2ms）。"""
    if sys.platform != "win32":
        raise OSError("not windows")
    try:
        rows = nettool_core.query_adapters_win32()
    except RuntimeError as exc:
        raise OSError(str(exc)) from exc

    adapters: list[AdapterInfo] = []
    snapshots: dict[str, AdapterSnapshot] = {}
    for row in rows:
        name = str(row.get("name") or "").strip()
        if not name:
            continue
        desc = str(row.get("description") or "").strip()
        status = str(row.get("status") or "").strip()
        mac = str(row.get("mac") or "").strip()
        if_index = int(row.get("if_index") or 0)
        hardware = bool(row.get("hardware"))
        vlan_supported = bool(row.get("vlan_supported"))
        vlan_raw = row.get("vlan_id")
        vlan_id = int(vlan_raw) if (vlan_supported and vlan_raw is not None) else None

        adapters.append(
            AdapterInfo(
                name=name,
                description=desc,
                status=status,
                mac=mac,
                if_index=if_index,
                hardware=hardware,
            )
        )
        snapshots[name.casefold()] = AdapterSnapshot(
            name=name,
            description=desc,
            status=status,
            mac=mac,
            dhcp_enabled=bool(row.get("dhcp_enabled")),
            ip_address=str(row.get("ip_address") or ""),
            subnet_mask=str(row.get("subnet_mask") or ""),
            gateway=str(row.get("gateway") or ""),
            dns_dhcp=bool(row.get("dns_dhcp")),
            dns_servers=[str(s) for s in (row.get("dns_servers") or []) if str(s).strip()],
            vlan_supported=vlan_supported,
            vlan_id=vlan_id,
            ipv6_dhcp_enabled=bool(row.get("ipv6_dhcp_enabled", True)),
            ipv6_address=str(row.get("ipv6_address") or ""),
            ipv6_link_local=str(row.get("ipv6_link_local") or ""),
            ipv6_prefix=int(row.get("ipv6_prefix") or 0),
            ipv6_gateway=str(row.get("ipv6_gateway") or ""),
            ipv6_dns_dhcp=bool(row.get("ipv6_dns_dhcp", True)),
            ipv6_dns_servers=[str(s) for s in (row.get("ipv6_dns_servers") or []) if str(s).strip()],
        )

    adapters.sort(key=lambda adapter: (not adapter.hardware, adapter.name.casefold()))
    return adapters, snapshots


def list_adapters() -> list[AdapterInfo]:
    if sys.platform == "win32":
        try:
            adapters, _ = _win32_query_all()
            if adapters:
                return adapters
        except Exception as exc:  # noqa: BLE001
            log.info("win32 list_adapters fallback to PowerShell: %s", exc)
    return _adapters_from_json(_payload_json(_LIST_BODY, timeout=30))


def list_adapters_and_read(preferred_names: list[str] | tuple[str, ...] = ()) -> tuple[list[AdapterInfo], AdapterSnapshot | None]:
    """優先使用原生 Win32 API (< 2ms) 取得網卡清單與目標快照，失敗時自動退回單次 PowerShell 查詢。"""
    cleaned = [name.strip() for name in preferred_names if (name or "").strip()]
    if sys.platform == "win32":
        try:
            adapters, snapshots = _win32_query_all()
            if adapters:
                picked_name = ""
                for want in cleaned:
                    if want.casefold() in snapshots:
                        picked_name = want.casefold()
                        break
                if not picked_name:
                    up_item = next((a for a in adapters if a.status == "Up"), None)
                    picked_name = (up_item or adapters[0]).name.casefold()
                return adapters, snapshots.get(picked_name)
        except Exception as exc:  # noqa: BLE001
            log.info("win32 list_adapters_and_read fallback to PowerShell: %s", exc)

    literals = ", ".join(_ps_literal(name) for name in cleaned)
    body = _LIST_AND_READ_BODY.replace("__PREFERRED__", literals, 1)
    raw = _payload_json(body, timeout=30)
    if not isinstance(raw, dict):
        raise NetworkError("網卡資料格式不正確。")
    adapters = _adapters_from_json(raw.get("adapters"))
    snap_raw = raw.get("snapshot")
    snapshot = _snapshot_from_json(snap_raw) if isinstance(snap_raw, dict) else None
    return adapters, snapshot


def read_adapter(name: str) -> AdapterSnapshot:
    target = (name or "").strip()
    if sys.platform == "win32" and target:
        try:
            _, snapshots = _win32_query_all()
            snap = snapshots.get(target.casefold())
            if snap is not None:
                return snap
        except Exception as exc:  # noqa: BLE001
            log.info("win32 read_adapter fallback to PowerShell: %s", exc)
    # 找不到時退回 PowerShell，才能正確辨識「已停用 (Disabled)」網卡或回報找不到網卡
    body = _READ_BODY.replace("__NAME__", _ps_literal(target), 1)
    return _snapshot_from_json(_payload_json(body, timeout=30))


def get_adapter_status(name: str) -> str:
    target = (name or "").strip()
    if sys.platform == "win32" and target:
        try:
            _, snapshots = _win32_query_all()
            snap = snapshots.get(target.casefold())
            if snap is not None:
                return snap.status
        except Exception:  # noqa: BLE001
            pass
    body = _STATUS_BODY.replace("__NAME__", _ps_literal(target), 1)
    payload = _payload(body, timeout=20)
    return payload.splitlines()[0].strip() if payload else ""


def set_vlan(name: str, vlan_id: int) -> None:
    body = _SET_VLAN_BODY.replace("__NAME__", _ps_literal(name), 1).replace("__VLAN__", str(int(vlan_id)), 1)
    code, stdout, stderr = _run_powershell(_wrap(body), timeout=60)
    if code == 0:
        return
    text = (stderr or stdout).strip()
    _raise_if_not_found(text)
    if "VLAN_UNSUPPORTED" in text:
        raise VlanNotSupportedError()
    detail = _friendly(text)
    raise NetworkError(detail or "無法修改 VLAN ID。")


def _netsh_name(name: str) -> str:
    cleaned = name.replace('"', "").replace("\r", "").replace("\n", "").strip()
    if not cleaned:
        raise NetworkError("網卡名稱是空的。")
    return f'"{cleaned}"'


def _is_already_enabled(output: str) -> bool:
    lowered = output.lower()
    return (
        "dhcp is already enabled" in lowered
        or "already enabled on this interface" in lowered
        or "已經在此介面上啟用" in output
    )


def _run_netsh(command: str, timeout: float = 45, ignore_already_enabled: bool = False) -> None:
    log.info("command: %s", command)
    try:
        proc = subprocess.run(
            command,
            capture_output=True,
            timeout=timeout,
            creationflags=CREATE_NO_WINDOW,
            startupinfo=_startupinfo(),
            shell=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise NetworkError("網卡指令逾時。請稍後按「重新讀取狀態」。") from exc
    except FileNotFoundError as exc:
        raise NetworkError("找不到 netsh。") from exc
    output = (_decode_oem(proc.stdout) + "\n" + _decode_oem(proc.stderr)).strip()
    log.info("netsh rc=%s %s", proc.returncode, output)
    if proc.returncode != 0:
        if ignore_already_enabled and _is_already_enabled(output):
            return
        raise NetworkError(_friendly(output) or f"netsh 失敗（代碼 {proc.returncode}）")


def _set_ip(profile: Profile, adapter_name: str) -> None:
    if profile.dhcp_enabled:
        log.info("rust netsh ipv4 dhcp on %s", adapter_name)
        try:
            nettool_core.apply_ipv4_address(adapter_name, True, "", "", "")
        except RuntimeError as exc:
            raise NetworkError(_friendly(str(exc)) or str(exc)) from exc
        return
    address = profile.ip_address.strip()
    mask = canonical_mask(profile.subnet_mask)
    if not is_ipv4(address) or not is_netmask(mask):
        raise NetworkError("固定 IP 或子網路遮罩格式不正確。")
    gateway = profile.gateway.strip()
    if gateway and not is_ipv4(gateway):
        raise NetworkError("預設閘道格式不正確。")
    log.info("rust netsh ipv4 static %s/%s gw=%s on %s", address, mask, gateway or "none", adapter_name)
    try:
        nettool_core.apply_ipv4_address(adapter_name, False, address, mask, gateway)
    except RuntimeError as exc:
        raise NetworkError(_friendly(str(exc)) or str(exc)) from exc


def _set_dns(profile: Profile, adapter_name: str) -> None:
    if profile.dns_dhcp:
        log.info("rust netsh dns dhcp on %s", adapter_name)
        try:
            nettool_core.apply_ipv4_dns(adapter_name, True, "", "")
        except RuntimeError as exc:
            raise NetworkError(_friendly(str(exc)) or str(exc)) from exc
        return
    primary = profile.dns_primary.strip()
    secondary = profile.dns_secondary.strip()
    if primary and not is_ipv4(primary):
        raise NetworkError("主 DNS 格式不正確。")
    if secondary and not is_ipv4(secondary):
        raise NetworkError("次 DNS 格式不正確。")
    log.info("rust netsh dns static %s / %s on %s", primary or "none", secondary or "-", adapter_name)
    try:
        nettool_core.apply_ipv4_dns(adapter_name, False, primary, secondary)
    except RuntimeError as exc:
        raise NetworkError(_friendly(str(exc)) or str(exc)) from exc


def _set_ipv6(profile: Profile, adapter_name: str) -> None:
    mode = (profile.ipv6_mode or "keep").strip().lower()
    if mode == "keep":
        return
    if mode == "auto":
        log.info("rust netsh ipv6 auto on %s", adapter_name)
        try:
            nettool_core.apply_ipv6_address(adapter_name, "auto", "", 64, "")
        except RuntimeError as exc:
            raise NetworkError(_friendly(str(exc)) or str(exc)) from exc
        return
    addr6 = profile.ipv6_address.strip()
    prefix6 = int(profile.ipv6_prefix or 64)
    gw6 = profile.ipv6_gateway.strip()
    if not is_ipv6(addr6):
        raise NetworkError("固定 IPv6 位址格式不正確。")
    if gw6 and not is_ipv6(gw6):
        raise NetworkError("IPv6 預設閘道格式不正確。")
    log.info("rust netsh ipv6 static %s/%s gw=%s on %s", addr6, prefix6, gw6 or "none", adapter_name)
    try:
        nettool_core.apply_ipv6_address(adapter_name, "static", addr6, prefix6, gw6)
    except RuntimeError as exc:
        raise NetworkError(_friendly(str(exc)) or str(exc)) from exc


def _set_dns6(profile: Profile, adapter_name: str) -> None:
    mode = (profile.ipv6_dns_mode or "keep").strip().lower()
    if mode == "keep":
        return
    if mode == "auto":
        log.info("rust netsh ipv6 dns auto on %s", adapter_name)
        try:
            nettool_core.apply_ipv6_dns(adapter_name, "auto", "", "")
        except RuntimeError as exc:
            raise NetworkError(_friendly(str(exc)) or str(exc)) from exc
        return
    primary = profile.ipv6_dns_primary.strip()
    secondary = profile.ipv6_dns_secondary.strip()
    if primary and not is_ipv6(primary):
        raise NetworkError("主 IPv6 DNS 格式不正確。")
    if secondary and not is_ipv6(secondary):
        raise NetworkError("次 IPv6 DNS 格式不正確。")
    log.info("rust netsh ipv6 dns static %s / %s on %s", primary or "none", secondary or "-", adapter_name)
    try:
        nettool_core.apply_ipv6_dns(adapter_name, "static", primary, secondary)
    except RuntimeError as exc:
        raise NetworkError(_friendly(str(exc)) or str(exc)) from exc


def _ipv6_matches_before(before: AdapterSnapshot, profile: Profile) -> bool:
    mode = (profile.ipv6_mode or "keep").strip().lower()
    if mode == "keep":
        return True
    if mode == "auto":
        return bool(before.ipv6_dhcp_enabled)
    if before.ipv6_dhcp_enabled:
        return False
    if normalize_ipv6(before.ipv6_address) != normalize_ipv6(profile.ipv6_address):
        return False
    if int(before.ipv6_prefix or 0) != int(profile.ipv6_prefix or 64):
        return False
    return normalize_ipv6(before.ipv6_gateway) == normalize_ipv6(profile.ipv6_gateway)


def _dns6_matches_before(before: AdapterSnapshot, profile: Profile) -> bool:
    mode = (profile.ipv6_dns_mode or "keep").strip().lower()
    if mode == "keep":
        return True
    if mode == "auto":
        return bool(before.ipv6_dns_dhcp)
    expected = [normalize_ipv6(x) for x in (profile.ipv6_dns_primary.strip(), profile.ipv6_dns_secondary.strip()) if x]
    actual = [normalize_ipv6(item) for item in (before.ipv6_dns_servers or []) if item.strip()]
    if not expected:
        return before.ipv6_dns_dhcp or not actual
    return (not before.ipv6_dns_dhcp) and actual == expected


def _resolve(name: str, adapters: list[AdapterInfo]) -> AdapterInfo:
    folded = name.strip().casefold()
    for adapter in adapters:
        if adapter.name.casefold() == folded:
            return adapter
    raise AdapterNotFoundError(name.strip())


def _wait_until_ready(name: str, timeout: float = 12.0) -> str:
    # 修改 VLAN 常會讓網卡重啟 1 到 3 秒。改用毫秒級原生查詢等待狀態連續兩次穩定，不啟動額外 PowerShell。
    time.sleep(2.0)
    deadline = time.monotonic() + max(1.0, float(timeout))
    previous = ""
    latest = ""
    while time.monotonic() < deadline:
        try:
            latest = get_adapter_status(name).strip()
        except NetworkError:
            latest = ""
        if latest in {"Up", "Disconnected"} and latest == previous:
            return latest
        previous = latest
        time.sleep(0.5)
    return latest


def _unsupported_text(text: str) -> bool:
    lowered = text.lower()
    needles = ("vlan_unsupported", "not supported", "does not support", "不支援")
    return any(needle in lowered or needle in text for needle in needles)


def _ip_matches_before(before: AdapterSnapshot, profile: Profile) -> bool:
    if profile.dhcp_enabled != before.dhcp_enabled:
        return False
    if profile.dhcp_enabled:
        return True
    if before.ip_address.strip() != profile.ip_address.strip():
        return False
    want_mask = normalize_mask(profile.subnet_mask) or profile.subnet_mask.strip()
    have_mask = normalize_mask(before.subnet_mask) or before.subnet_mask.strip()
    if have_mask != want_mask:
        return False
    return before.gateway.strip() == profile.gateway.strip()


def _dns_matches_before(before: AdapterSnapshot, profile: Profile) -> bool:
    expected = [x for x in (profile.dns_primary.strip(), profile.dns_secondary.strip()) if x]
    actual = [item.strip() for item in before.dns_servers if item.strip()]
    if profile.dns_dhcp:
        return before.dns_dhcp
    if not expected:
        return before.dns_dhcp or not actual
    return (not before.dns_dhcp) and actual == expected


def apply_profile(profile: Profile) -> ApplyResult:
    """依序處理 VLAN、IP、DNS，再讀回實際狀態。"""
    errors = validate_profile(profile)
    if errors:
        raise NetworkError("\n".join(errors))

    # 單次查詢同時驗證網卡存在、檢查啟用狀態並取得變更前快照（免去先 list_adapters 再 read_adapter）
    before = read_adapter(profile.adapter_name.strip())
    if before.status == "Disabled":
        raise NetworkError(f"網卡「{before.name}」已停用。請先在 Windows 啟用該網卡。")

    name = before.name
    log.info("apply profile %s (%s) on %s", profile.id, profile.name, name)
    desired = int(profile.vlan_id or 0)
    if before.vlan_supported:
        current = 0 if before.vlan_id is None else int(before.vlan_id)
        vlan_change = current != desired
    else:
        vlan_change = desired != 0

    vlan_unsupported = False
    vlan_other = ""
    if vlan_change:
        try:
            set_vlan(name, desired)
            _wait_until_ready(name)
        except VlanNotSupportedError:
            vlan_unsupported = True
        except NetworkError as exc:
            message = str(exc)
            if desired != 0 and _unsupported_text(message):
                vlan_unsupported = True
            else:
                vlan_other = message

    vlan_applied = vlan_change and not vlan_unsupported and not vlan_other
    ip_change = vlan_applied or not _ip_matches_before(before, profile)
    dns_change = vlan_applied or not _dns_matches_before(before, profile)
    ipv6_change = (profile.ipv6_mode != "keep") and (vlan_applied or not _ipv6_matches_before(before, profile))
    dns6_change = (profile.ipv6_dns_mode != "keep") and (vlan_applied or not _dns6_matches_before(before, profile))

    if ip_change:
        try:
            _set_ip(profile, name)
        except NetworkError as exc:
            extra = ""
            if vlan_applied:
                extra = "\nVLAN 可能已變更，請按「重新讀取狀態」確認。"
            raise NetworkError(f"IP 設定失敗：{exc}{extra}") from exc

    if dns_change:
        try:
            _set_dns(profile, name)
        except NetworkError as exc:
            raise NetworkError(f"DNS 設定失敗（IP 可能已變更）：{exc}") from exc

    if ipv6_change:
        try:
            _set_ipv6(profile, name)
        except NetworkError as exc:
            raise NetworkError(f"IPv6 設定失敗：{exc}") from exc

    if dns6_change:
        try:
            _set_dns6(profile, name)
        except NetworkError as exc:
            raise NetworkError(f"IPv6 DNS 設定失敗：{exc}") from exc

    ignore_vlan = vlan_unsupported or bool(vlan_other)
    if not vlan_applied and not ip_change and not dns_change and not ipv6_change and not dns6_change:
        snapshot = before
    else:
        settle = 1.5 if (vlan_applied or profile.dhcp_enabled or profile.dns_dhcp or profile.ipv6_mode == "auto") else 0.4
        time.sleep(settle)
        snapshot = read_adapter(name)
        deadline = time.monotonic() + 4.0
        while time.monotonic() < deadline and not snapshot_matches(snapshot, profile, ignore_vlan=ignore_vlan):
            time.sleep(1.0)
            snapshot = read_adapter(name)

    warnings: list[str] = []
    if vlan_unsupported:
        warnings.append(VLAN_UNSUPPORTED_MESSAGE)
    elif vlan_other:
        warnings.append(f"VLAN 設定未完成（{vlan_other}）。已繼續套用 IP 與 DNS。")
    reasons = mismatch_reasons(snapshot, profile, ignore_vlan=ignore_vlan)
    if reasons:
        warnings.append(
            "指令已執行，但重新讀取的狀態與組別不完全一致：\n" + "\n".join(f"• {item}" for item in reasons)
        )
    log.info("apply finished profile %s warnings=%s", profile.id, len(warnings))
    return ApplyResult(snapshot=snapshot, warnings=warnings, vlan_unsupported=vlan_unsupported)


def restore_dhcp(adapter_name: str) -> ApplyResult:
    """清除指定網卡的固定 IP、DNS 與 VLAN，改回 DHCP。"""
    name = (adapter_name or "").strip()
    if not name:
        raise NetworkError("沒有可清除的網卡。請先按「重新讀取」。")
    profile = Profile(
        id=0,
        name="恢復 DHCP",
        adapter_name=name,
        dhcp_enabled=True,
        ip_address="",
        subnet_mask="",
        gateway="",
        dns_dhcp=True,
        dns_primary="",
        dns_secondary="",
        vlan_id=0,
    )
    return apply_profile(profile)
