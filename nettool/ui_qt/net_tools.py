# -*- coding: utf-8 -*-
"""
net_tools.py — Ping / Tracert / Port 掃描的「真實」參考實作（不依賴 UI）

* windows_ping()   : 每個序號呼叫一次 `ping -4 -n 1 -w <ms> -l <size> <ip>`，逐筆解析
                     （好處：可立即取消、連續模式簡單、序號由我們控制）
* windows_tracert(): `tracert -4 -h <hops> -w <ms> [-d] <ip>`，逐行讀 stdout 解析
* tcp_scan()       : 純 socket TCP connect 掃描（不需 nmap，跨平台），有併發上限

所有函式簽名皆為 (…, cancel: threading.Event, emit: Callable[[dict], None])：
  - emit(dict) 串流回報事件（格式見 backend_interface.NetworkBackend 的說明）
  - cancel.set() 後應盡快返回（子行程會被 kill）
  - 目標錯誤 → raise BackendError

解析器同時支援英文與繁體中文 Windows 的輸出（中文系統會輸出
「回覆自 …: 位元組=32 時間<1ms TTL=64」「要求等候逾時。」等字樣）。
"""
from __future__ import annotations

import errno
import json
import os
import queue
import re
import socket
import subprocess
import sys
import tempfile
import threading
import time
from concurrent.futures import FIRST_COMPLETED, ThreadPoolExecutor, wait
from typing import Callable, Optional

import nettool_core
from nettool import oui as _oui_mod
from nettool.oui import format_mac, lookup_vendor

from .backend_interface import BackendError
from .validators import is_ipv4, is_ipv6, normalize_ipv6

Emit = Callable[[dict], None]

# ---------------------------------------------------------------------------
# 常用通道 & 服務名稱
# ---------------------------------------------------------------------------
SERVICES = {
    20: "FTP-Data", 21: "FTP", 22: "SSH", 23: "Telnet", 25: "SMTP", 53: "DNS", 67: "DHCP",
    69: "TFTP", 80: "HTTP", 88: "Kerberos", 102: "S7comm", 110: "POP3", 111: "RPCbind",
    123: "NTP", 135: "MS-RPC", 137: "NetBIOS-NS", 139: "NetBIOS", 143: "IMAP", 161: "SNMP",
    389: "LDAP", 443: "HTTPS", 445: "SMB", 465: "SMTPS", 502: "Modbus", 514: "Syslog",
    515: "LPD", 548: "AFP", 554: "RTSP", 587: "SMTP-Sub", 631: "IPP", 636: "LDAPS",
    873: "rsync", 993: "IMAPS", 995: "POP3S", 1080: "SOCKS", 1194: "OpenVPN", 1433: "MSSQL",
    1521: "Oracle", 1723: "PPTP", 1883: "MQTT", 2049: "NFS", 2222: "SSH-Alt", 3000: "HTTP-Dev",
    3128: "Squid", 3306: "MySQL", 3389: "RDP", 4840: "OPC-UA", 5000: "UPnP/HTTP", 5060: "SIP",
    5353: "mDNS", 5432: "PostgreSQL", 5900: "VNC", 5985: "WinRM", 5986: "WinRM-S",
    6379: "Redis", 8000: "HTTP-Alt", 8008: "HTTP-Alt", 8080: "HTTP-Proxy", 8081: "HTTP-Alt",
    8443: "HTTPS-Alt", 8883: "MQTT-TLS", 8888: "HTTP-Alt", 9000: "HTTP-Alt", 9090: "Web-Mgmt",
    9100: "JetDirect", 9200: "Elastic", 10000: "Webmin", 27017: "MongoDB", 44818: "EtherNet/IP",
}

COMMON_PORTS = [21, 22, 23, 25, 53, 80, 102, 110, 135, 139, 143, 161, 389, 443, 445, 502,
                554, 587, 993, 995, 1433, 1521, 1883, 3306, 3389, 4840, 5000, 5432, 5900,
                5985, 6379, 8000, 8080, 8081, 8443, 8888, 9000, 9100, 44818]


def service_name(port: int) -> str:
    return SERVICES.get(port, "")


# ---------------------------------------------------------------------------
# 共用
# ---------------------------------------------------------------------------
def resolve_ipv4(target: str) -> str:
    ip, _ = resolve_target(target, family="ipv4")
    return ip


def resolve_target(target: str, family: str = "auto") -> tuple[str, int]:
    """解析目標為 (IP 字串, socket.AF_INET 或 socket.AF_INET6)。
    family: 'auto'（優先判斷輸入格式，主機名稱則 IPv4 優先再 IPv6）、'ipv4'、'ipv6'。
    """
    t = (target or "").strip()
    if not t:
        raise BackendError("請輸入目標 IP 或主機名稱。")
    if is_ipv4(t):
        return t, socket.AF_INET
    if is_ipv6(t, allow_zone=True):
        return normalize_ipv6(t), socket.AF_INET6

    fam = (family or "auto").strip().lower()
    if fam == "ipv4":
        af_order = (socket.AF_INET,)
    elif fam == "ipv6":
        af_order = (socket.AF_INET6,)
    else:
        af_order = (socket.AF_INET, socket.AF_INET6)

    for af in af_order:
        try:
            infos = socket.getaddrinfo(t, None, af, socket.SOCK_STREAM)
        except (socket.gaierror, UnicodeError, OSError):
            continue
        if infos:
            addr = infos[0][4][0]
            return (normalize_ipv6(addr) if af == socket.AF_INET6 else addr), af

    if fam == "ipv6":
        raise BackendError(f"無法解析「{t}」的 IPv6 (AAAA) 位址，請確認 DNS 或網路支援 IPv6。")
    raise BackendError(f"無法解析主機名稱「{t}」，請確認名稱或 DNS 設定。")


def _console_encoding() -> str:
    """ping.exe / tracert.exe 以 OEM code page 輸出（繁中 Windows = cp950）。"""
    if sys.platform == "win32":
        try:
            import ctypes
            return f"cp{ctypes.windll.kernel32.GetOEMCP()}"
        except Exception:
            return "mbcs"
    return "utf-8"


_NO_WINDOW = 0x08000000   # CREATE_NO_WINDOW：不閃黑色主控台視窗


def _popen(args):
    kw = {}
    if sys.platform == "win32":
        si = subprocess.STARTUPINFO()
        si.dwFlags |= subprocess.STARTF_USESHOWWINDOW     # wShowWindow 預設 0 = SW_HIDE
        kw = {"creationflags": _NO_WINDOW, "startupinfo": si}
    return subprocess.Popen(args, stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
                            stdin=subprocess.DEVNULL, **kw)


def _run_capture(args, cancel: threading.Event, timeout: float) -> Optional[str]:
    """執行並收集輸出；取消（或逾時）時 kill 並回傳 None。"""
    proc = _popen(args)
    end = time.monotonic() + timeout
    while proc.poll() is None:
        if cancel.wait(0.03) or time.monotonic() > end:
            proc.kill()
            proc.wait()
            return None
    return proc.stdout.read().decode(_console_encoding(), errors="replace")


# ---------------------------------------------------------------------------
# Ping
# ---------------------------------------------------------------------------
_REPLY_RE = re.compile(
    r"(?:bytes|位元組)\s*=\s*(\d+).*?(?:time|時間)\s*([=<])\s*(\d+)\s*ms.*?TTL\s*=\s*(\d+)",
    re.I | re.S)
# Windows `ping -6` 輸出沒有 bytes= 與 TTL=，例：「回覆自 2001:db8::1: 時間=12ms」/ "Reply from ::1: time<1ms"
_REPLY6_RE = re.compile(
    r"(?:Reply from|回覆自)\s+([0-9a-fA-F:]+(?:%[^\s:]+)?)\s*:\s*(?:time|時間)\s*([=<])\s*(\d+)\s*ms",
    re.I)
_FROM_RE = re.compile(r"(?:Reply from|回覆自)\s+([\d.]+|[0-9a-fA-F:]+(?:%[^\s:]+)?)", re.I)
_TIMEOUT_RE = re.compile(r"timed out|逾時", re.I)


def parse_ping_output(text: str, seq: int, target_ip: str) -> dict:
    """解析單次 `ping -4/-6 -n 1` 的完整輸出 → reply / timeout / error 事件。"""
    text = text or ""
    m = _REPLY_RE.search(text)
    if m:
        frm = _FROM_RE.search(text)
        t = int(m.group(3))
        return {"type": "reply", "seq": seq, "ip": frm.group(1) if frm else target_ip,
                "bytes": int(m.group(1)), "time_ms": 0.0 if m.group(2) == "<" else float(t),
                "ttl": int(m.group(4))}
    m6 = _REPLY6_RE.search(text)
    if m6:
        t = int(m6.group(3))
        return {"type": "reply", "seq": seq, "ip": m6.group(1),
                "bytes": 32, "time_ms": 0.0 if m6.group(2) == "<" else float(t),
                "ttl": None}
    if _TIMEOUT_RE.search(text):
        return {"type": "timeout", "seq": seq, "message": "要求等候逾時"}
    # 例如 "Reply from 192.168.1.5: Destination host unreachable." /「目的地主機無法連線。」
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    msg = lines[1] if len(lines) > 1 else (lines[0] if lines else "無回應")
    return {"type": "error", "seq": seq, "message": msg}


def windows_ping(target: str, count: int, timeout_ms: int, cancel: threading.Event,
                 emit: Emit, size: int = 32, interval: float = 1.0, family: str = "auto"):
    """count <= 0 代表連續模式（直到 cancel）。自動依目標選擇 ping -4 或 ping -6。"""
    ip, af = resolve_target(target, family=family)
    flag = "-6" if af == socket.AF_INET6 else "-4"
    emit({"type": "start", "target": target, "ip": ip, "bytes": size})
    seq = 0
    while not cancel.is_set() and (count <= 0 or seq < count):
        seq += 1
        t0 = time.monotonic()
        out = _run_capture(["ping", flag, "-n", "1", "-w", str(int(timeout_ms)),
                            "-l", str(int(size)), ip], cancel, timeout_ms / 1000 + 5)
        if out is None:
            return
        emit(parse_ping_output(out, seq, ip))
        if count <= 0 or seq < count:
            cancel.wait(max(0.0, interval - (time.monotonic() - t0)))


# ---------------------------------------------------------------------------
# 同網段快速範圍輪詢（由 Rust nettool_core 原生 Win32 IcmpSendEcho + SendARP 驅動）
# ---------------------------------------------------------------------------
def probe_icmp_win32(ip: str, timeout_ms: int = 200) -> tuple[bool, Optional[float], Optional[int]]:
    """使用 Rust Win32 IcmpSendEcho 單次探測。回傳 (是否成功, RTT ms, TTL)。"""
    ok, rtt, ttl = nettool_core.probe_icmp(ip, max(50, int(timeout_ms)))
    return bool(ok), rtt, ttl


def probe_arp_win32(ip: str) -> str:
    """使用 Rust Win32 SendARP API 探測同網段 MAC 位址。成功回傳 XX-XX-XX-XX-XX-XX，否則空字串。"""
    return str(nettool_core.probe_arp(ip) or "")


def probe_lan_host(ip: str, timeout_ms: int = 200,
                   icmp_fn=probe_icmp_win32, arp_fn=probe_arp_win32) -> dict:
    """對單一 IP 執行 ICMP + ARP 混合探測並補齊 OUI 廠牌資訊。"""
    icmp_ok, rtt, ttl = icmp_fn(ip, timeout_ms)
    mac = arp_fn(ip)
    mac_fmt = format_mac(mac) if mac else ""
    vendor = lookup_vendor(mac_fmt) if mac_fmt else ""

    if icmp_ok:
        return {
            "type": "sweep_host",
            "ip": ip,
            "online": True,
            "mode": "icmp",
            "time_ms": rtt if rtt is not None else 0.0,
            "ttl": ttl,
            "mac": mac_fmt,
            "vendor": vendor,
        }
    if mac_fmt:
        return {
            "type": "sweep_host",
            "ip": ip,
            "online": True,
            "mode": "arp_only",
            "time_ms": None,
            "ttl": None,
            "mac": mac_fmt,
            "vendor": vendor,
        }
    return {"type": "sweep_host", "ip": ip, "online": False}


def windows_ping_sweep(target: str, ips: list[str], timeout_ms: int, concurrency: int,
                       cancel: threading.Event, emit: Emit,
                       probe_fn: Optional[Callable[[str, int], dict]] = None) -> None:
    """高並發（無 GIL Rust 執行緒池、預設 100 並發、200ms 逾時）單一 C 網段 ICMP + ARP 快速輪詢。"""
    if not ips:
        raise BackendError("沒有可掃描的 IP 位址。")
    workers = max(1, min(int(concurrency or 100), len(ips), 128))
    timeout = max(50, int(timeout_ms or 200))

    emit({
        "type": "sweep_start",
        "target": target,
        "total": len(ips),
        "timeout_ms": timeout,
        "concurrency": workers,
    })

    if probe_fn is None:
        # 確保執行檔同目錄的 oui_custom.csv 已同步載入至 Rust 記憶體
        _oui_mod._ensure_custom_loaded()
        nettool_core.ping_sweep(list(ips), timeout, workers, emit, cancel.is_set)
        return

    # 測試注入自訂 probe_fn 時維持 Python 路徑
    it = iter(ips)
    ex = ThreadPoolExecutor(max_workers=workers)
    try:
        pending = set()

        def _submit_more():
            while len(pending) < workers and not cancel.is_set():
                try:
                    ip = next(it)
                except StopIteration:
                    break
                pending.add(ex.submit(probe_fn, ip, timeout))

        _submit_more()
        while pending:
            if cancel.is_set():
                for fut in pending:
                    fut.cancel()
                return
            done, pending = wait(pending, timeout=0.05, return_when=FIRST_COMPLETED)
            for fut in done:
                if cancel.is_set():
                    return
                try:
                    ev = fut.result()
                except Exception:  # noqa: BLE001
                    continue
                emit(ev)
            _submit_more()
    finally:
        ex.shutdown(wait=False, cancel_futures=True)


def windows_ndp_discover(target: str, timeout_ms: int, cancel: threading.Event, emit: Emit) -> None:
    """IPv6 同網段鄰居探索：先送出 ff02::1 Multicast Ping 喚醒節點，再由 Rust 讀取 Windows NDP 鄰居表＋OUI 辨識。"""
    t = (target or "ff02::1").strip()
    if t.lower() == "ndp":
        t = "ff02::1"
    timeout = max(200, int(timeout_ms or 600))
    _oui_mod._ensure_custom_loaded()

    # 喚醒同網段 IPv6 節點（即使無回應也不報錯，仍續讀本機 NDP 鄰居快取）
    _run_capture(["ping", "-6", "-n", "1", "-w", str(min(timeout, 1500)), t], cancel, 3.0)
    if cancel.is_set():
        return
    try:
        rows = nettool_core.query_ipv6_neighbors_win32()
    except RuntimeError as exc:
        raise BackendError(f"無法讀取 Windows IPv6 鄰居快取：{exc}") from exc

    emit({
        "type": "ndp_start",
        "target": t,
        "total": len(rows),
        "timeout_ms": timeout,
    })
    for row in rows:
        if cancel.is_set():
            return
        state = str(row.get("state") or "")
        emit({
            "type": "sweep_host",
            "ip": str(row.get("ip") or ""),
            "online": True,
            "mode": "icmp6" if state == "reachable" else "ndp_only",
            "time_ms": None,
            "ttl": None,
            "mac": str(row.get("mac") or ""),
            "vendor": str(row.get("vendor") or ""),
            "ndp_state": state,
        })


# ---------------------------------------------------------------------------
# Tracert
# ---------------------------------------------------------------------------
_RTT = r"(\*|<?\s*\d+\s*ms)"
_HOP_RE = re.compile(rf"^\s*(\d{{1,3}})\s+{_RTT}\s+{_RTT}\s+{_RTT}\s+(.*?)\s*$", re.I)
_BRACKET_RE = re.compile(r"^(.*?)\s*\[([\d.]+|[0-9a-fA-F:]+)\]$")


def _rtt(tok: str) -> Optional[float]:
    tok = tok.strip()
    if tok == "*":
        return None
    if tok.startswith("<"):
        return 0.0                      # "<1 ms" → 0.0，UI 顯示為 <1
    return float(re.sub(r"[^\d]", "", tok))


def parse_tracert_line(line: str) -> Optional[dict]:
    """'  3    12 ms    11 ms    *     h1.hinet.net [168.95.1.1]' 或 IPv6 → hop 事件；非躍點行回傳 None。"""
    m = _HOP_RE.match(line or "")
    if not m:
        return None
    rtts = [_rtt(m.group(i)) for i in (2, 3, 4)]
    addr = m.group(5)
    ip, host = "", ""
    b = _BRACKET_RE.match(addr)
    if b:
        host, ip = b.group(1).strip(), b.group(2)
    elif is_ipv4(addr):
        ip = addr
    elif is_ipv6(addr, allow_zone=True):
        ip = normalize_ipv6(addr)
    else:   # 「要求等候逾時。」或 "192.168.1.1 reports: Destination host unreachable."
        ipm = re.search(r"(\d{1,3}(?:\.\d{1,3}){3}|[0-9a-fA-F]*:[0-9a-fA-F:]+)", addr)
        ip = ipm.group(1) if ipm else ""
    return {"type": "hop", "hop": int(m.group(1)), "rtts": rtts, "ip": ip, "host": host}


def windows_tracert(target: str, max_hops: int, timeout_ms: int, resolve: bool,
                    cancel: threading.Event, emit: Emit, family: str = "auto"):
    ip, af = resolve_target(target, family=family)
    flag = "-6" if af == socket.AF_INET6 else "-4"
    emit({"type": "start", "target": target, "ip": ip, "max_hops": max_hops})
    args = ["tracert", flag, "-h", str(int(max_hops)), "-w", str(int(timeout_ms))]
    if not resolve:
        args.append("-d")              # 不反查主機名稱（快很多）
    args.append(ip)
    proc = _popen(args)
    enc = _console_encoding()
    q: "queue.Queue[Optional[bytes]]" = queue.Queue()

    def reader():
        for raw in iter(proc.stdout.readline, b""):
            q.put(raw)
        q.put(None)

    threading.Thread(target=reader, daemon=True).start()
    last = None
    while True:
        if cancel.is_set():
            proc.kill(); proc.wait()
            return
        try:
            raw = q.get(timeout=0.05)
        except queue.Empty:
            continue
        if raw is None:
            break
        hop = parse_tracert_line(raw.decode(enc, errors="replace"))
        if hop:
            last = hop
            emit(hop)
    proc.wait()
    emit({"type": "done", "reached": bool(last and last.get("ip") == ip)})


# ---------------------------------------------------------------------------
# TCP connect 掃描（由 Rust nettool_core 無 GIL 執行緒池驅動）
# ---------------------------------------------------------------------------
def probe_tcp(ip: str, port: int, timeout_s: float) -> tuple[str, float]:
    """回傳 (open|closed|filtered, 耗時 ms)。closed = 對方回 RST；filtered = 逾時/無回應。"""
    timeout_ms = max(50, int(round(float(timeout_s) * 1000)))
    state, ms = nettool_core.probe_tcp(ip, int(port), timeout_ms)
    return str(state), float(ms)


def tcp_scan(target: str, ports: list[int], timeout_ms: int, concurrency: int,
             cancel: threading.Event, emit: Emit, family: str = "auto"):
    ip, _ = resolve_target(target, family=family)
    emit({"type": "start", "target": target, "ip": ip, "total": len(ports)})
    if not ports:
        return
    timeout = max(50, int(timeout_ms or 400))
    workers = max(1, min(int(concurrency or 100), 512, len(ports)))

    def _emit_with_service(ev: dict) -> None:
        ev["service"] = service_name(int(ev["port"]))
        emit(ev)

    nettool_core.tcp_scan(ip, [int(p) for p in ports], timeout, workers, _emit_with_service, cancel.is_set)


# ---------------------------------------------------------------------------
# Test-NetConnection -Port（TCP 三次握手 + DNS + 路由）
# ---------------------------------------------------------------------------
TNC_MAX_PORTS = 64
_JSON_BEGIN = "___NETTOOL_JSON_BEGIN___"
_JSON_END = "___NETTOOL_JSON_END___"


def tnc_port_state(tcp) -> str:
    """TcpTestSucceeded：True 代表三次握手成功、有程式在聽。"""
    if tcp is True:
        return "open"
    if tcp is False:
        return "closed"
    return "filtered"


def _as_str_list(value) -> list[str]:
    if value is None:
        return []
    if isinstance(value, str):
        text = value.strip()
        return [text] if text else []
    if isinstance(value, list):
        return [str(item).strip() for item in value if str(item).strip()]
    text = str(value).strip()
    return [text] if text else []


def _ps_quote(value: str) -> str:
    return "'" + value.replace("'", "''") + "'"


def _ipv4_or_blank(value) -> str:
    """只留下點分 IPv4。SourceAddress 的 CIM 字串不顯示。"""
    if isinstance(value, list):
        for item in value:
            found = _ipv4_or_blank(item)
            if found:
                return found
        return ""
    text = str(value or "").strip()
    return text if is_ipv4(text) else ""


# SourceAddress 在這台 Windows 上是 MSFT_NetIPAddress，[string] 會變成 CIM 路徑。
_TNC_IPV4_FN = (
    "function ConvertTo-NettoolIPv4 {\n"
    "  param($Value)\n"
    "  if ($null -eq $Value) { return '' }\n"
    "  $candidates = @()\n"
    "  if ($Value -is [string]) {\n"
    "    $candidates += $Value\n"
    "  } else {\n"
    "    foreach ($name in @('IPAddress','IPAddressToString')) {\n"
    "      try {\n"
    "        $got = $Value.$name\n"
    "        if ($null -ne $got) { $candidates += [string]$got }\n"
    "      } catch {}\n"
    "    }\n"
    "    try { $candidates += [string]$Value } catch {}\n"
    "  }\n"
    "  foreach ($item in @($candidates)) {\n"
    "    $text = ([string]$item).Trim()\n"
    "    if ($text -match '^(?:\\d{1,3}\\.){3}\\d{1,3}$') { return $text }\n"
    "  }\n"
    "  return ''\n"
    "}\n"
)


def _decode_ps(data: bytes) -> str:
    if not data:
        return ""
    if data.startswith(b"\xff\xfe") or data.startswith(b"\xfe\xff"):
        return data.decode("utf-16")
    if data.count(b"\x00") > max(1, len(data) // 4):
        return data.decode("utf-16-le", errors="replace")
    for encoding in ("utf-8-sig", "utf-8", _console_encoding()):
        try:
            return data.decode(encoding)
        except UnicodeDecodeError:
            continue
    return data.decode("utf-8", errors="replace")


def _json_payload(text: str) -> dict:
    start = text.find(_JSON_BEGIN)
    end = text.find(_JSON_END, start + len(_JSON_BEGIN)) if start >= 0 else -1
    if start < 0 or end < 0:
        tail = " ".join(line.strip() for line in (text or "").splitlines() if line.strip())[-240:]
        raise BackendError(tail or "Test-NetConnection 沒有回傳結果。")
    try:
        data = json.loads(text[start + len(_JSON_BEGIN):end].strip())
    except json.JSONDecodeError as exc:
        raise BackendError("Test-NetConnection 的結果無法解析。") from exc
    if not isinstance(data, dict):
        raise BackendError("Test-NetConnection 的結果格式不正確。")
    if data.get("kind") == "error":
        raise BackendError(str(data.get("message") or "Test-NetConnection 失敗。"))
    return data


def _run_powershell(body: str, cancel: threading.Event, timeout: float) -> Optional[str]:
    """執行 PowerShell。取消或逾時會殺掉行程並回傳 None。"""
    fd, path = tempfile.mkstemp(suffix=".ps1")
    os.close(fd)
    proc = None
    try:
        with open(path, "w", encoding="utf-8-sig", newline="\n") as handle:
            handle.write(body)
        proc = _popen(["powershell", "-NoProfile", "-NonInteractive",
                       "-ExecutionPolicy", "Bypass", "-File", path])
        chunks: list[bytes] = []

        def reader():
            try:
                chunks.append(proc.stdout.read() or b"")
            except Exception:
                pass

        thread = threading.Thread(target=reader, daemon=True)
        thread.start()
        deadline = time.monotonic() + timeout
        while proc.poll() is None:
            if cancel.is_set() or time.monotonic() > deadline:
                proc.kill()
                proc.wait()
                thread.join(2)
                return None
            cancel.wait(0.05)
        thread.join(2)
        return _decode_ps(b"".join(chunks))
    finally:
        if proc is not None and proc.poll() is None:
            proc.kill()
            proc.wait()
        try:
            os.remove(path)
        except OSError:
            pass


def _tnc_script(computer: str, port: Optional[int]) -> str:
    quoted = _ps_quote(computer)
    probe = (
        f"$r = Test-NetConnection -ComputerName {quoted} -Port {int(port)} -WarningAction SilentlyContinue\n"
        "$sw.Stop()\n"
        "$payload = [ordered]@{\n"
        "  kind='port'; remote=[string]$r.RemoteAddress; port=[int]$r.RemotePort;\n"
        "  tcp=$r.TcpTestSucceeded; ping=$r.PingSucceeded;\n"
        "  source=(ConvertTo-NettoolIPv4 $r.SourceAddress); iface=[string]$r.InterfaceAlias;\n"
        "  ms=[math]::Round($sw.Elapsed.TotalMilliseconds, 1)\n"
        "}\n"
        if port is not None else
        f"$r = Test-NetConnection -ComputerName {quoted} -TraceRoute -Hops 20 -WarningAction SilentlyContinue\n"
        "$sw.Stop()\n"
        "$addrs = @()\n"
        "try {\n"
        f"  $addrs = @([System.Net.Dns]::GetHostAddresses({quoted}) | "
        "Where-Object { $_.AddressFamily -eq 'InterNetwork' } | ForEach-Object { $_.IPAddressToString })\n"
        "} catch {}\n"
        "$payload = [ordered]@{\n"
        "  kind='route'; remote=[string]$r.RemoteAddress; ping=$r.PingSucceeded;\n"
        "  source=(ConvertTo-NettoolIPv4 $r.SourceAddress); iface=[string]$r.InterfaceAlias;\n"
        "  hops=@($r.TraceRoute | ForEach-Object { [string]$_ }); addresses=$addrs;\n"
        "  ms=[math]::Round($sw.Elapsed.TotalMilliseconds, 1)\n"
        "}\n"
    )
    return (
        "$ProgressPreference='SilentlyContinue'\n"
        "$WarningPreference='SilentlyContinue'\n"
        "$ErrorActionPreference='Stop'\n"
        + _TNC_IPV4_FN +
        "$sw=[Diagnostics.Stopwatch]::StartNew()\n"
        "try {\n"
        f"{probe}"
        "  Write-Output '___NETTOOL_JSON_BEGIN___'\n"
        "  $payload | ConvertTo-Json -Compress -Depth 4\n"
        "  Write-Output '___NETTOOL_JSON_END___'\n"
        "} catch {\n"
        "  Write-Output '___NETTOOL_JSON_BEGIN___'\n"
        "  ([ordered]@{ kind='error'; message=$_.Exception.Message }) | ConvertTo-Json -Compress\n"
        "  Write-Output '___NETTOOL_JSON_END___'\n"
        "}\n"
    )


def tnc_scan(target: str, ports: list[int], cancel: threading.Event, emit: Emit,
             route_timeout: float = 90.0, port_timeout: float = 35.0):
    """Test-NetConnection：先解析 DNS 並追蹤路由，再對每個 Port 做 TCP 三次握手。"""
    from .validators import validate_host

    name = (target or "").strip()
    error = validate_host(name)
    if error:
        raise BackendError(error)
    chosen = [int(port) for port in ports]
    if not chosen:
        raise BackendError("請至少指定一個 Port。")
    if len(chosen) > TNC_MAX_PORTS:
        raise BackendError(
            f"Test-NetConnection 會逐一做 TCP 三次握手，一次最多 {TNC_MAX_PORTS} 個 Port。請縮小範圍。"
        )
    if cancel.is_set():
        return

    route_text = _run_powershell(_tnc_script(name, None), cancel, route_timeout)
    if route_text is None:
        return
    route = _json_payload(route_text)
    addresses = _as_str_list(route.get("addresses"))
    ip = str(route.get("remote") or "").strip() or (addresses[0] if addresses else "")
    if not ip:
        ip = resolve_ipv4(name)
    hops = _as_str_list(route.get("hops"))
    emit({"type": "start", "target": name, "ip": ip, "total": len(chosen), "mode": "tnc"})
    emit({
        "type": "dns", "name": name, "ip": ip, "addresses": addresses or ([ip] if ip else []),
        "succeeded": bool(addresses or ip),
    })
    ping = route.get("ping")
    emit({
        "type": "route", "hops": hops, "ping": bool(ping) if isinstance(ping, bool) else None,
        "source": _ipv4_or_blank(route.get("source")), "interface": str(route.get("iface") or ""),
    })

    for port in chosen:
        if cancel.is_set():
            return
        text = _run_powershell(_tnc_script(name, port), cancel, port_timeout)
        if text is None:
            return
        data = _json_payload(text)
        tcp = data.get("tcp")
        if isinstance(tcp, str):
            tcp = tcp.strip().lower() == "true"
        state = tnc_port_state(tcp if isinstance(tcp, bool) else None)
        remote = str(data.get("remote") or "").strip()
        if remote:
            ip = remote
        emit({
            "type": "port", "port": int(data.get("port") or port), "state": state,
            "ms": data.get("ms"), "service": service_name(port), "handshake": True,
            "listen": state == "open", "source": _ipv4_or_blank(data.get("source")),
            "interface": str(data.get("iface") or ""),
        })
