# Third-Party Notices / 第三方套件與資料授權聲明

This project (**NetProfileSwitcher**) is licensed under the **GNU General Public License v3.0 (GPL-3.0)**. See [LICENSE](LICENSE) for the full license text.

This software incorporates or depends on the following third-party software and datasets:

---

## 1. PyQt6

- **Project**: PyQt6 (Python bindings for Qt 6)
- **Copyright**: Riverbank Computing Limited
- **License**: GNU General Public License v3.0 (GPL-3.0)
- **Website**: https://www.riverbankcomputing.com/software/pyqt/
- **Notes**: Used as the desktop GUI framework under `nettool/ui_qt/`.

## 2. Qt 6

- **Project**: Qt Framework (`PyQt6-Qt6`)
- **Copyright**: The Qt Company Ltd. and contributors
- **License**: GNU Lesser General Public License v3.0 (LGPL-3.0) / GNU General Public License v3.0 (GPL-3.0)
- **Website**: https://www.qt.io/

## 3. Wireshark `manuf` OUI Database & IEEE OUI Registry

- **Source**: Wireshark `manuf` file (`https://www.wireshark.org/download/automated/data/manuf`), compiled from the IEEE Standards Association OUI registry (`https://standards-oui.ieee.org/`) and Wireshark community assignments.
- **Copyright**: Wireshark Foundation and contributors; IEEE Standards Association (for underlying OUI registrations).
- **License**: GNU General Public License v2.0 or later (GPL-2.0-or-later), compatible with GPL-3.0.
- **Website**: https://www.wireshark.org/
- **Usage in this project**: Transformed and compressed into `nettool/_oui_data.py` for offline MAC address vendor identification (`nettool/oui.py`), with concise brand-name normalization and explicit mappings for common industrial/surveillance/virtualization OUIs.

## 4. PyInstaller (Build-Time Packaging Tool)

- **Project**: PyInstaller
- **License**: GNU General Public License v2.0 (or later) with the PyInstaller Bootloader Exception
- **Website**: https://pyinstaller.org/
- **Notes**: Used only at build time (`build.ps1`) to bundle the application into a standalone Windows executable.

## 5. Python & Python Standard Library

- **Project**: CPython
- **Copyright**: Python Software Foundation
- **License**: Python Software Foundation License Version 2 (PSF-2.0)
- **Website**: https://www.python.org/

---

## Notice / 附註

All trademarks, brand names, and product names referenced in the offline OUI vendor database (such as ASUS, Cisco, Dahua, Gigabyte, Hikvision, Intel, Realtek, Synology, QNAP, Zyxel, etc.) are the property of their respective owners and are used solely for hardware identification purposes.
