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

from nettool.oui import format_mac, lookup_vendor

from .backend_interface import BackendError
from .validators import is_ipv4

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
    target = (target or "").strip()
    if is_ipv4(target):
        return target
    try:
        infos = socket.getaddrinfo(target, None, socket.AF_INET, socket.SOCK_STREAM)
    except (socket.gaierror, UnicodeError, OSError):
        raise BackendError(f"無法解析主機名稱「{target}」，請確認名稱或 DNS 設定。") from None
    if not infos:
        raise BackendError(f"「{target}」沒有 IPv4 位址。")
    return infos[0][4][0]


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
_FROM_RE = re.compile(r"(?:Reply from|回覆自)\s+([\d.]+)", re.I)
_TIMEOUT_RE = re.compile(r"timed out|逾時", re.I)


def parse_ping_output(text: str, seq: int, target_ip: str) -> dict:
    """解析單次 `ping -n 1` 的完整輸出 → reply / timeout / error 事件。"""
    text = text or ""
    m = _REPLY_RE.search(text)
    if m:
        frm = _FROM_RE.search(text)
        t = int(m.group(3))
        return {"type": "reply", "seq": seq, "ip": frm.group(1) if frm else target_ip,
                "bytes": int(m.group(1)), "time_ms": 0.0 if m.group(2) == "<" else float(t),
                "ttl": int(m.group(4))}
    if _TIMEOUT_RE.search(text):
        return {"type": "timeout", "seq": seq, "message": "要求等候逾時"}
    # 例如 "Reply from 192.168.1.5: Destination host unreachable." /「目的地主機無法連線。」
    lines = [l.strip() for l in text.splitlines() if l.strip()]
    msg = lines[1] if len(lines) > 1 else (lines[0] if lines else "無回應")
    return {"type": "error", "seq": seq, "message": msg}


def windows_ping(target: str, count: int, timeout_ms: int, cancel: threading.Event,
                 emit: Emit, size: int = 32, interval: float = 1.0):
    """count <= 0 代表連續模式（直到 cancel）。"""
    ip = resolve_ipv4(target)
    emit({"type": "start", "target": target, "ip": ip, "bytes": size})
    seq = 0
    while not cancel.is_set() and (count <= 0 or seq < count):
        seq += 1
        t0 = time.monotonic()
        out = _run_capture(["ping", "-4", "-n", "1", "-w", str(int(timeout_ms)),
                            "-l", str(int(size)), ip], cancel, timeout_ms / 1000 + 5)
        if out is None:
            return
        emit(parse_ping_output(out, seq, ip))
        if count <= 0 or seq < count:
            cancel.wait(max(0.0, interval - (time.monotonic() - t0)))


# ---------------------------------------------------------------------------
# 同網段快速範圍輪詢（Windows IcmpSendEcho + SendARP 混合探測）
# ---------------------------------------------------------------------------
_SWEEP_PAYLOAD = b"nettool_sweep_probe_123456789012"
_WIN_API_LOCK = threading.Lock()
_WIN_IPHLPAPI = None
_ICMP_REPLY_CLS = None


def _init_win_iphlpapi():
    global _WIN_IPHLPAPI, _ICMP_REPLY_CLS
    if _WIN_IPHLPAPI is not None:
        return _WIN_IPHLPAPI, _ICMP_REPLY_CLS
    with _WIN_API_LOCK:
        if _WIN_IPHLPAPI is not None:
            return _WIN_IPHLPAPI, _ICMP_REPLY_CLS
        import ctypes
        from ctypes import wintypes

        class _IpOptionInformation(ctypes.Structure):
            _fields_ = [
                ("Ttl", ctypes.c_ubyte),
                ("Tos", ctypes.c_ubyte),
                ("Flags", ctypes.c_ubyte),
                ("OptionsSize", ctypes.c_ubyte),
                ("OptionsData", ctypes.c_void_p),
            ]

        class _IcmpEchoReply(ctypes.Structure):
            _fields_ = [
                ("Address", ctypes.c_uint32),
                ("Status", ctypes.c_uint32),
                ("RoundTripTime", ctypes.c_uint32),
                ("DataSize", ctypes.c_uint16),
                ("Reserved", ctypes.c_uint16),
                ("Data", ctypes.c_void_p),
                ("Options", _IpOptionInformation),
            ]

        dll = ctypes.windll.iphlpapi
        dll.IcmpCreateFile.restype = wintypes.HANDLE
        dll.IcmpCloseHandle.argtypes = [wintypes.HANDLE]
        dll.IcmpCloseHandle.restype = wintypes.BOOL
        dll.IcmpSendEcho.argtypes = [
            wintypes.HANDLE,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.c_uint16,
            ctypes.c_void_p,
            ctypes.c_void_p,
            ctypes.c_uint32,
            ctypes.c_uint32,
        ]
        dll.IcmpSendEcho.restype = ctypes.c_uint32
        dll.SendARP.argtypes = [
            ctypes.c_uint32,
            ctypes.c_uint32,
            ctypes.c_void_p,
            ctypes.POINTER(ctypes.c_uint32),
        ]
        dll.SendARP.restype = ctypes.c_uint32
        _WIN_IPHLPAPI = dll
        _ICMP_REPLY_CLS = _IcmpEchoReply
        return dll, _IcmpEchoReply


def probe_icmp_win32(ip: str, timeout_ms: int = 200) -> tuple[bool, Optional[float], Optional[int]]:
    """使用 Windows IcmpSendEcho 單次探測。回傳 (是否成功, RTT ms, TTL)。"""
    import ctypes

    dll, reply_cls = _init_win_iphlpapi()
    dest = int.from_bytes(socket.inet_aton(ip), "little")
    handle = dll.IcmpCreateFile()
    if not handle or handle == ctypes.c_void_p(-1).value:
        return False, None, None
    try:
        buf_size = ctypes.sizeof(reply_cls) + len(_SWEEP_PAYLOAD) + 64
        buf = ctypes.create_string_buffer(buf_size)
        count = dll.IcmpSendEcho(
            handle,
            dest,
            _SWEEP_PAYLOAD,
            len(_SWEEP_PAYLOAD),
            None,
            buf,
            buf_size,
            max(50, int(timeout_ms)),
        )
        if count > 0:
            reply = reply_cls.from_buffer_copy(buf)
            if reply.Status == 0:
                return True, float(reply.RoundTripTime), int(reply.Options.Ttl)
        return False, None, None
    except OSError:
        return False, None, None
    finally:
        try:
            dll.IcmpCloseHandle(handle)
        except OSError:
            pass


def probe_arp_win32(ip: str) -> str:
    """使用 Windows SendARP API 探測同網段 MAC 位址。成功回傳 XX-XX-XX-XX-XX-XX，否則空字串。"""
    import ctypes

    dll, _ = _init_win_iphlpapi()
    dest = int.from_bytes(socket.inet_aton(ip), "little")
    mac_buf = (ctypes.c_ubyte * 8)()
    mac_len = ctypes.c_uint32(6)
    try:
        rc = dll.SendARP(dest, 0, mac_buf, ctypes.byref(mac_len))
    except OSError:
        return ""
    if rc != 0 or mac_len.value != 6:
        return ""
    raw = bytes(mac_buf[:6])
    if raw == b"\x00" * 6 or raw == b"\xff" * 6:
        return ""
    return format_mac(raw.hex())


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
    """高並發（預設 50 執行緒、200ms 逾時）單一 C 網段 ICMP + ARP 快速輪詢。"""
    if not ips:
        raise BackendError("沒有可掃描的 IP 位址。")
    workers = max(1, min(int(concurrency or 100), len(ips), 128))
    timeout = max(50, int(timeout_ms or 200))
    fn = probe_fn or (lambda ip, ms: probe_lan_host(ip, ms))

    emit({
        "type": "sweep_start",
        "target": target,
        "total": len(ips),
        "timeout_ms": timeout,
        "concurrency": workers,
    })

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
                pending.add(ex.submit(fn, ip, timeout))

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


# ---------------------------------------------------------------------------
# Tracert
# ---------------------------------------------------------------------------
_RTT = r"(\*|<?\s*\d+\s*ms)"
_HOP_RE = re.compile(rf"^\s*(\d{{1,3}})\s+{_RTT}\s+{_RTT}\s+{_RTT}\s+(.*?)\s*$", re.I)
_BRACKET_RE = re.compile(r"^(.*?)\s*\[([\d.]+)\]$")


def _rtt(tok: str) -> Optional[float]:
    tok = tok.strip()
    if tok == "*":
        return None
    if tok.startswith("<"):
        return 0.0                      # "<1 ms" → 0.0，UI 顯示為 <1
    return float(re.sub(r"[^\d]", "", tok))


def parse_tracert_line(line: str) -> Optional[dict]:
    """'  3    12 ms    11 ms    *     h1.hinet.net [168.95.1.1]' → hop 事件；非躍點行回傳 None。"""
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
    else:   # 「要求等候逾時。」或 "192.168.1.1 reports: Destination host unreachable."
        ipm = re.search(r"(\d{1,3}(?:\.\d{1,3}){3})", addr)
        ip = ipm.group(1) if ipm else ""
    return {"type": "hop", "hop": int(m.group(1)), "rtts": rtts, "ip": ip, "host": host}


def windows_tracert(target: str, max_hops: int, timeout_ms: int, resolve: bool,
                    cancel: threading.Event, emit: Emit):
    ip = resolve_ipv4(target)
    emit({"type": "start", "target": target, "ip": ip, "max_hops": max_hops})
    args = ["tracert", "-4", "-h", str(int(max_hops)), "-w", str(int(timeout_ms))]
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
# TCP connect 掃描
# ---------------------------------------------------------------------------
_REFUSED = {errno.ECONNREFUSED, 10061}          # 10061 = WSAECONNREFUSED


def probe_tcp(ip: str, port: int, timeout_s: float) -> tuple[str, float]:
    """回傳 (open|closed|filtered, 耗時 ms)。closed = 對方回 RST；filtered = 逾時/無回應。

    Windows 上對已設 timeout 的 socket 呼叫 connect_ex 會立刻回傳 WSAEWOULDBLOCK，
    不會等到 RST 或逾時。改用會阻塞的 connect()，才能分出關閉與過濾。
    """
    t0 = time.monotonic()
    s = socket.socket(socket.AF_INET, socket.SOCK_STREAM)
    s.settimeout(timeout_s)
    rc = -1
    try:
        s.connect((ip, int(port)))
        rc = 0
    except ConnectionRefusedError:
        rc = errno.ECONNREFUSED
    except socket.timeout:
        rc = -1
    except OSError as exc:
        rc = exc.errno if exc.errno is not None else -1
        if getattr(exc, "winerror", None) in _REFUSED:
            rc = 10061
    finally:
        try:
            s.close()
        except OSError:
            pass
    ms = (time.monotonic() - t0) * 1000
    if rc == 0:
        return "open", ms
    if rc in _REFUSED:
        return "closed", ms
    return "filtered", ms


def tcp_scan(target: str, ports: list[int], timeout_ms: int, concurrency: int,
             cancel: threading.Event, emit: Emit):
    ip = resolve_ipv4(target)
    emit({"type": "start", "target": target, "ip": ip, "total": len(ports)})
    timeout_s = max(0.05, timeout_ms / 1000)
    workers = max(1, min(int(concurrency), 512, len(ports) or 1))
    it = iter(ports)
    pool = ThreadPoolExecutor(max_workers=workers, thread_name_prefix="scan")
    pending = {}
    try:
        def fill():
            while len(pending) < workers and not cancel.is_set():
                p = next(it, None)
                if p is None:
                    return
                pending[pool.submit(probe_tcp, ip, p, timeout_s)] = p

        fill()
        while pending and not cancel.is_set():
            done, _ = wait(list(pending), timeout=0.1, return_when=FIRST_COMPLETED)
            for f in done:
                port = pending.pop(f)
                state, ms = f.result()
                emit({"type": "port", "port": port, "state": state, "ms": round(ms, 1),
                      "service": service_name(port)})
            fill()
    finally:
        pool.shutdown(wait=False, cancel_futures=True)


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
