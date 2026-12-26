# Changelog / 版本異動紀錄

All notable changes to **NetProfileSwitcher** are documented in this file.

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
