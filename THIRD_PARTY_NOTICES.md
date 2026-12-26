# Third-Party Notices / 第三方元件與資料來源聲明

This project (**NetProfileSwitcher**) is licensed under the **MIT License**. See [LICENSE](LICENSE) for the full license text.

This software incorporates or depends on the following third-party software and datasets:

---

## 1. PySide6 (Qt for Python) & Qt 6

- **Project**: PySide6 / Shiboken6 / Qt 6 (`PySide6-Essentials`)
- **Copyright**: The Qt Company Ltd. and contributors
- **License**: GNU Lesser General Public License v3.0 (LGPL-3.0) — https://www.gnu.org/licenses/lgpl-3.0.txt
- **Website**: https://www.qt.io/qt-for-python
- **Notes**: Used as the desktop GUI framework under `nettool/ui_qt/`. In accordance with LGPL-3.0 (https://www.gnu.org/licenses/lgpl-3.0.txt), complete source code and build scripts (`build.ps1`) are provided so users may relink or replace Qt / PySide6 libraries, and portable `--onedir` distributions keep Qt shared libraries externally replaceable.

## 2. Rust Core Crates (`rust/nettool_core`)

- **Core Crates**:
  - `pyo3` (MIT OR Apache-2.0) — https://pyo3.rs/
  - `windows-sys` / `windows-targets` (MIT OR Apache-2.0) — https://github.com/microsoft/windows-rs
  - `flate2` / `miniz_oxide` / `zlib-rs` (MIT / Apache-2.0 / Zlib) — https://github.com/rust-lang/flate2-rs
- **License Policy**: All direct and transitive Rust crates in `rust/nettool_core` use permissive licenses (MIT, Apache-2.0, BSD, Zlib, or Unicode-3.0). No GPL or AGPL crates are included.

## 3. IEEE SA Official OUI Registry (`oui.csv`)

- **Source**: IEEE Standards Association Registration Authority — MA-L (OUI) Public Listing (`https://standards-oui.ieee.org/oui/oui.csv`).
- **Usage in this project**: Processed directly via `scripts/update_ieee_oui.py` into `rust/nettool_core/data/oui_ieee.zlib` for offline MAC address vendor identification (`rust/nettool_core/src/oui.rs`), with concise brand-name normalization for common surveillance, networking, NAS, virtualization, and PC hardware vendors. No GPL-licensed third-party OUI compilation (such as Wireshark `manuf`) is used.

## 4. PyInstaller (Build-Time Packaging Tool)

- **Project**: PyInstaller
- **License**: GNU General Public License v2.0 (or later) with the PyInstaller Bootloader Exception
- **Website**: https://pyinstaller.org/
- **Notes**: Used only at build time (`build.ps1`) to package the application for Windows.

## 5. Python & Python Standard Library

- **Project**: CPython
- **Copyright**: Python Software Foundation
- **License**: Python Software Foundation License Version 2 (PSF-2.0)
- **Website**: https://www.python.org/

---

## Notice / 備註

All trademarks, brand names, and product names referenced in the offline OUI vendor database (such as ASUS, Cisco, Dahua, Gigabyte, Hikvision, Intel, MikroTik, Realtek, Synology, QNAP, Zyxel, etc.) are the property of their respective owners and are used solely for hardware identification purposes.
