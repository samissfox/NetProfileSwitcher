# Changelog / 版本異動紀錄

All notable changes to **NetProfileSwitcher** are documented in this file.

---

## [v4.10] - 2026-12-26

### Dual-Stack IPv6 & Quick Terminal Launcher / 雙堆疊 IPv6 與快速終端機
- **Full IPv4 / IPv6 Dual-Stack Support (Option C Embedded Side Switch)**:
  - Added a compact 28px vertical **`v4 / v6` segmented toggle (`ProtoSwitch`)** embedded on the right inside status/config cards across all 5 tabs (Quick Switch, Manual Config, Ping, Tracert, Port Scan) and Profile Editor, plus a titlebar `IPv4 / IPv6` indicator badge — preserving the exact `456px` window footprint with zero conflict against Edge Dock.
  - Extended `Profile` & `AppConfig` (`ipv6_mode: keep/auto/static`, `ipv6_address`, `ipv6_prefix`, `ipv6_gateway`, `ipv6_dns_mode`, `ipv6_dns_primary`, `ipv6_dns_secondary`, `ip_view_mode`) with full backward compatibility for existing IPv4-only `config.json`.
  - Extended **Rust Win32 core (`nettool_core` v4.1.0)**: `GetAdaptersAddresses(AF_UNSPEC)` now extracts IPv6 unicast (preferring permanent/manual Global/ULA addresses over random temporary addresses), link-local `fe80::`, IPv6 gateways, and static/auto IPv6 DNS (filtering Windows `fec0:0:0:ffff::*` placeholders); added `apply_ipv6_address`, `apply_ipv6_dns`, and `query_ipv6_neighbors_win32` (`GetIpNetTable2(AF_INET6)` + Rust offline OUI lookup).
  - Upgraded Ping, Tracert, and TCP Port Scanner to dual-stack (`ping -4/-6` with continuous IPv6 Ping support including `ff02::1`, `tracert -4/-6`, IPv6 socket connect), added **IPv6 NDP Link-Local Neighbor Discovery (`ff02::1` / `ndp`)** with offline IEEE OUI vendor identification, and updated the quick-fill menu across Ping, Tracert, and Port Scan to autofill active IPv6 IP, Link-Local (`fe80::`), IPv6 gateway, and primary/secondary IPv6 DNS in `v6` mode.
- **One-Click CMD & PowerShell Launchers**:
  - Added compact **`CMD`** and **`PS`** quick-launch buttons directly in the Quick Switch section bar to spawn standalone `cmd.exe` or `powershell.exe` consoles inheriting the current administrator privileges without blocking the UI.
- **Tests & Documentation**:
  - Expanded automated coverage to **11 Rust unit tests** + **70 Python/PySide6 headless & Win32 tests**, and refreshed bilingual README & v4.10 screenshots (including IPv6 view).

---

## [v4.00] - 2026-12-26

### License & Architecture / 授權與架構重大升級
- **License migrated to MIT**: Replaced all GPL-encumbered components and datasets so the entire project source code is cleanly licensed under the **MIT License** (see [LICENSE](LICENSE) and [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)).
- **GUI migrated from PyQt6 (GPL-3.0) to PySide6 (LGPL-3.0)**: Migrated all desktop UI components and headless tests to `PySide6-Essentials>=6.5` with zero runtime `PyQt6` dependency.
- **Native Rust Core (`rust/nettool_core` via PyO3 `abi3-py310` + `windows-sys`)**:
  - **Win32 Adapter & Registry Query**: Replaced 300+ lines of Python `ctypes` with Rust `GetAdaptersAddresses` + Registry (`RegOpenKeyExW` / `RegQueryValueExW`) reading all adapters, IPv4/mask/gateway/DNS, and VLAN metadata in ~4–6 ms without spawning PowerShell.
  - **Native `netsh` IP/DNS Control**: Rust executes `netsh` with `CREATE_NO_WINDOW`, Win32 `MultiByteToWideChar(CP_OEMCP)` decoding, and idempotent DHCP handling.
  - **GIL-Free High-Concurrency Scanners**: Moved C-subnet ICMP (`IcmpSendEcho` with proper 64-bit `ICMP_ECHO_REPLY32`) + `SendARP` hybrid sweep and TCP connect port scanner into native Rust worker threads with `AtomicBool` instant cancellation.
  - **Official IEEE SA Offline OUI Engine**: Replaced GPL Wireshark `manuf` data (`nettool/_oui_data.py`) with 40,768 clean official IEEE SA MA-L entries (`rust/nettool_core/data/oui_ieee.zlib`, reproducible via `scripts/update_ieee_oui.py`), lazy-loaded into an `O(1)` Rust `HashMap<u32, String>` (~0.6 µs/lookup), preserving random MAC (`2/6/A/E`) detection and `oui_custom.csv` override.

### Packaging & Release / 打包與發佈
- Upgraded `build.ps1` to a single-command pipeline: builds Rust `nettool_core`, packages both standalone `--onefile` `NetProfileSwitcher.exe` and LGPL-3.0-friendly `--onedir` `NetProfileSwitcher-v4.00-win64-portable.zip` (with external replaceable Qt DLLs, `LICENSE`, and `THIRD_PARTY_NOTICES.md`), and signs both executables with SHA256 Authenticode + DigiCert RFC3161 timestamp.
- Expanded automated test coverage to **11 Rust unit tests** + **63 Python/PySide6 headless & Win32 tests**.

---

## [v3.03] - 2026-12-20

- Initial public open-source release (formerly GPL-3.0 / PyQt6).
- 6-profile quick switch (`Ctrl+1`–`Ctrl+6`), one-click Restore DHCP, dedicated Manual IP/DNS/VLAN tab, 3-second diff-checked auto-refresh, C-subnet ICMP+ARP rapid sweep with offline OUI vendor lookup, Tracert, TCP/Test-NetConnection port scanner, Edge Dock auto-collapse strip, and system tray controls.
