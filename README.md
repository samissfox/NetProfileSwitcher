# NetProfileSwitcher — 網路設定快速切換工具

> Windows 10 / 11 桌面端網路設定快速切換與現場診斷工具箱（PySide6 + Rust / 原生 Win32 API）。
>
> A fast, portable Windows 10/11 network profile switcher & field diagnostics toolbox built with PySide6, Rust (`nettool_core`), and native Win32 APIs.

**Language / 語言**：[繁體中文](#繁體中文) ｜ [English](#english)

**License**：[MIT License](LICENSE) ｜ **Third-Party Notices**：[THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)

---

## 繁體中文

### 介面預覽

| 快速切換、自動刷新與 CMD/PS | IPv6 雙堆疊側邊切換 | 手動設定 IPv4 / IPv6 / DNS | 同網段掃描與離線 OUI 廠牌辨識 |
| :---: | :---: | :---: | :---: |
| ![快速切換主頁](docs/screenshots/01-quick-switch.png) | ![IPv6 雙堆疊切換](docs/screenshots/04-ipv6-dual-stack.png) | ![手動設定分頁](docs/screenshots/02-manual-config.png) | ![同網段掃描與廠牌辨識](docs/screenshots/03-ping-arp-oui.png) |

### 專案特色

專為網管、系統整合（SI）、弱電監控、門禁與自動化現場工程師打造的免安裝工具，將日常最常切換的網卡參數與區網診斷整合於單一精簡深色介面：

* **一鍵快速切換（6 組預設設定，完整支援 IPv4 / IPv6 雙堆疊）**
  * 支援 2×3 卡片網格與快捷鍵 `Ctrl+1`～`Ctrl+6`，一鍵切換指定網卡的 **IPv4、子網路遮罩、預設閘道、主／次 DNS、DHCP、VLAN ID，以及 IPv6（不變更 / 自動 SLAAC / 固定位址、前置長度、閘道與 DNSv6）**。
  * 各分頁與組別編輯視窗右側內嵌精簡 **`v4 / v6` 直立分段撥桿**，不增加視窗寬度即可即時切換檢視與設定 IPv4 / IPv6，並與貼邊停靠零衝突；舊版純 IPv4 `config.json` 完全相容（預設 `不變更 IPv6`）。
  * 內建 **「恢復 DHCP」** 按鈕，一鍵清除固定 IP、DNS 與 VLAN 回歸自動取得；並於快速切換列內建 **`CMD`** 與 **`PS`** 快速按鈕，一鍵開啟繼承管理員權限的命令提示字元或 PowerShell 視窗。
  * 網卡驅動不支援 VLAN 時自動捕捉並提示，仍會安全完成 IP 與 DNS 套用。
* **手動設定分頁（即時設定 IPv4 / IPv6 / DNS）**
  * 在「切換」旁提供獨立「手動設定」頁，免修改 6 組範本即可直接針對任意網卡手動設定靜態 IPv4/IPv6、子網路遮罩（`/24` 或點分格式）／前置長度（`/64` 等）、閘道、VLAN 與 DNS，並支援一鍵「讀取現況」。
* **毫秒級 Rust 原生 Win32 狀態偵測與自動刷新**
  * 網卡狀態查詢由 **Rust 原生核心（`nettool_core` / `windows-sys`）** 直接呼叫 `GetAdaptersAddresses(AF_UNSPEC)` 與 Windows 登錄檔，單次完整讀取全部網卡的 IPv4、IPv6、DNS 與 VLAN 資訊僅需數毫秒，無需反覆啟動 PowerShell 子行程。
  * 支援 **自動刷新**（預設每 3 秒背景偵測、差量比對無變化不重繪），插拔網路線、取得 DHCP 或外部修改設定皆會即時更新主畫面、貼邊側條與系統匣圖示。
* **同網段快速掃描（IPv4 ICMP+ARP ＆ IPv6 NDP 鄰居探測）＋ 離線 OUI 廠牌辨識**
  * Ping 分頁除單一 IPv4／IPv6／主機名稱（皆支援連續 Ping）外，IPv4 支援單一 C 網段範圍格式（如 `192.168.1.1-254`、`192.168.1.0/24`，限制最多 255 個 IP 且禁止跨網段），IPv6 支援 **`ff02::1`（或 `ndp`）同鏈路 NDP 鄰居探測**（透過 Rust Win32 `GetIpNetTable2(AF_INET6)` 讀取鄰居表）。
  * IPv4 掃描由 Rust 無 GIL 原生執行緒池並發呼叫 **Windows `IcmpSendEcho`（200ms 逾時）＋ `SendARP`**：即使目標裝置防火牆關閉 ICMP，只要同網段有回應 ARP 仍可偵測在線並標示 `[在線 - 僅ARP]`。
  * 內建 **40,700+ 筆官方 IEEE SA 離線 OUI 廠牌資料庫**（Rust `O(1)` 查詢），涵蓋弱電監控（Hikvision、Dahua、ACTi、VIVOTEK、Axis、Hanwha、Uniview、HiSharp、LILIN、SOYAL、Chiyu）、網通無線、NAS／伺服器／虛擬機與 PC／手機晶片，並自動偵測隨機 MAC（Local Administered Bit = 1 → `隨機MAC/虛擬網卡`）。
* **雙堆疊 Tracert 與 Rust 高並發 TCP Port 掃描**
  * 整合雙堆疊 `tracert`（支援 IPv4 / IPv6 路由追蹤）與 Rust 無 GIL 高並發 TCP Port 掃描（支援 IPv4/IPv6 Socket 與 Windows `Test-NetConnection` 三次握手／路由資訊模式）；Ping、Tracert 與 Port 掃描皆支援依目前協定一鍵帶入網卡 IPv4／IPv6、Link-Local、閘道與 DNS。
* **螢幕貼邊停靠（Edge Dock）與系統匣**
  * 拖曳視窗至螢幕左／右邊緣自動吸附停靠，滑鼠移開自動收合為細側條、移入滑出；支援「永遠保持最上層」與系統匣快速切換。

---

### 系統需求

* **作業系統**：Windows 10 / Windows 11 (x64)
* **權限**：修改網卡 IP／DNS／VLAN 需要系統管理員權限（啟動時自動觸發 UAC 提權）。
* **原始碼執行需求**：Python 3.10+、`PySide6-Essentials>=6.5`、Rust 工具鏈（建置 `nettool_core`，詳見 [requirements.txt](requirements.txt)）。

---

### 快速開始

#### 1. 直接執行預編譯版（推薦）
於 **[Releases](https://github.com/samissfox/NetProfileSwitcher/releases)** 下載（或自行透過 `build.ps1` 打包）**單檔 `NetProfileSwitcher.exe`** 或 **可攜式 `NetProfileSwitcher-v4.10-win64-portable.zip`**，放於任意資料夾即可執行。設定檔 `config.json` 與紀錄檔 `nettool.log` 會自動建立於執行檔同目錄。

#### 2. 從原始碼建置並執行
```powershell
pip install -r requirements.txt maturin

# 編譯並安裝 Rust 原生核心模組 (nettool_core)
cd rust\nettool_core
maturin develop --release
cd ..\..

# 正式啟動（會透過 UAC 要求系統管理員權限）
python main.py

# 僅預覽介面（不提權、使用模擬後端，不修改真實網卡）
python main.py --no-elevate --mock
```

---

### 自訂 OUI 廠牌對照表外掛（`oui_custom.csv`）

若需免重新編譯就補充公司內部設備或覆寫特定 MAC 前綴廠牌，只要在執行檔（或 `main.py`）同目錄建立 UTF-8 編碼的 `oui_custom.csv`，程式啟動時會自動載入並**優先採用**：

```csv
# 前6碼（支援連字號或冒號）,廠牌名稱
C0-56-E3,機房 NVR 主機
00:13:57,一樓大門門禁控制器
```

---

### 測試與打包

#### 執行自動化單元測試（Rust + Python，不需實體網卡）
```powershell
# Rust 核心單元測試
cargo test --manifest-path rust\nettool_core\Cargo.toml --lib

# Python 核心與 PySide6 無頭介面測試
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest -v tests
```

#### 一條龍打包（Rust 核心 + 單檔 exe + 可攜 ZIP + Authenticode 數位簽章）
專案提供 [build.ps1](build.ps1)，自動編譯 `rust/nettool_core`、停用 UPX（`--noupx`）、嵌入 [version_info.txt](version_info.txt) PE 版本資訊，產出單檔 `dist\NetProfileSwitcher.exe` 與可攜式 `dist\NetProfileSwitcher-v4.10-win64-portable.zip`（Qt DLL 獨立外露以嚴謹符合 PySide6 LGPL-3.0 條款），並自動進行 SHA256 Authenticode 簽章：

```powershell
# 使用本機 Cert:\CurrentUser\My 憑證打包並簽章（無憑證時自動建立本機自簽憑證）
powershell -ExecutionPolicy Bypass -File .\build.ps1

# 使用商業／企業 .pfx 憑證簽章
powershell -ExecutionPolicy Bypass -File .\build.ps1 -CertPath .\codesign.pfx -CertPassword "你的密碼"

# 略過簽章僅打包
powershell -ExecutionPolicy Bypass -File .\build.ps1 -SkipSign
```

---

### 專案結構

```text
NetProfileSwitcher/
├── main.py                      # 主程式進入點（平台檢查、UAC 提權、啟動 PySide6 介面）
├── build.ps1                    # 一條龍 Rust + PyInstaller 打包與 Authenticode 簽章腳本
├── version_info.txt             # Windows PE 版本資訊資源
├── requirements.txt             # 執行期相依套件（PySide6-Essentials）
├── rust/
│   └── nettool_core/            # Rust 原生核心（PyO3 abi3-py310 + windows-sys）
│       ├── data/oui_ieee.zlib   # 壓縮內嵌之官方 IEEE SA OUI 離線資料庫
│       └── src/
│           ├── lib.rs           # PyO3 擴充模組匯出與 GIL 釋放串流層
│           ├── net.rs           # 原生 Win32 GetAdaptersAddresses / GetIpNetTable2 / Registry / netsh 雙堆疊套用
│           ├── tools.rs         # 無 GIL 高並發 ICMP+ARP 掃描與 TCP Port 掃描
│           └── oui.rs           # O(1) 離線 OUI 查表、隨機 MAC 偵測與自訂 CSV 載入
├── scripts/
│   └── update_ieee_oui.py       # 從 IEEE SA 官方 oui.csv 重建離線資料檔之腳本
├── nettool/
│   ├── admin.py                 # Windows 管理員權限檢查與 UAC 提權
│   ├── models.py                # Profile / AppConfig / AdapterSnapshot 資料模型
│   ├── config_store.py          # config.json 原子讀寫（無變更略過磁碟寫入）
│   ├── validators.py            # 核心與 UI 共用的單一欄位驗證規則
│   ├── matcher.py               # 網卡實際狀態與組別自動比對邏輯
│   ├── network.py               # 串接 Rust nettool_core 網卡控制與 PowerShell VLAN fallback
│   ├── oui.py                   # 串接 Rust nettool_core 離線 OUI 介面
│   └── ui_qt/                   # PySide6 (LGPL-3.0) 桌面介面層
│       ├── app.py               # PySide6 應用程式啟動與後端選擇
│       ├── backend_interface.py # UI 與後端抽象介面合約
│       ├── real_backend.py      # 真實 Windows 網路後端轉接層
│       ├── mock_backend.py      # 離線開發／測試用模擬後端
│       ├── main_window.py       # 主視窗、雙堆疊狀態面板、6 組卡片、CMD/PS 快速開啟、自動刷新與系統匣
│       ├── profile_dialog.py    # 6 組設定編輯視窗
│       ├── edge_dock.py         # 螢幕左右貼邊自動收合停靠控制器
│       ├── net_tools.py         # 串接 Rust 掃描引擎與雙堆疊 Ping / NDP / Tracert / TNC
│       └── pages/               # 手動設定、Ping、Tracert、Port 掃描分頁
└── tests/
    ├── test_core.py             # 核心驗證、比對、Rust OUI/掃描/Win32 與網路邏輯測試
    └── test_headless.py         # PySide6 無頭介面、停靠幾何、自動刷新與工具互動測試
```

---

### 問題回報與回饋

若遇到網卡／VLAN 相容性問題、程式錯誤、功能建議，或希望內建新的弱電／網通廠牌 OUI 前綴，歡迎透過 **[GitHub Issues](https://github.com/samissfox/NetProfileSwitcher/issues)** 提交回報（請附上版本號、Windows 版本與必要的 `nettool.log` 片段，切勿張貼真實公開 IP 或機敏資訊）。完整版本異動紀錄請參閱 [CHANGELOG.md](CHANGELOG.md)。

---

### 授權條款

本專案採用 **[MIT License](LICENSE)** 授權。第三方套件（PySide6 / Qt 6 LGPL-3.0、Rust Crates）與官方 IEEE OUI 資料庫來源聲明請參閱 [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md)。

---

## English

### Overview

**NetProfileSwitcher** is a portable Windows 10/11 desktop utility designed for network engineers, system integrators, CCTV/access-control technicians, and industrial automation field staff who frequently switch network adapter configurations and troubleshoot LAN devices offline.

### Screenshots

> *Note: The desktop UI is currently presented in Traditional Chinese.*

| Quick Switch, Auto-Refresh & CMD/PS | IPv6 Dual-Stack Side Switch | Manual IPv4 / IPv6 / DNS Config | LAN Sweep & Offline OUI Lookup |
| :---: | :---: | :---: | :---: |
| ![Quick Switch Main Window](docs/screenshots/01-quick-switch.png) | ![IPv6 Dual-Stack Side Switch](docs/screenshots/04-ipv6-dual-stack.png) | ![Manual IP and DNS Tab](docs/screenshots/02-manual-config.png) | ![C-Subnet Sweep and Offline OUI Lookup](docs/screenshots/03-ping-arp-oui.png) |

### Key Features

* **One-Click Profile Switching (6 Profiles, Full IPv4 / IPv6 Dual-Stack)**
  * 2×3 quick-switch grid with `Ctrl+1`–`Ctrl+6` shortcuts to switch **Static IPv4 / DHCP, Subnet Mask, Default Gateway, Primary/Secondary DNS, VLAN ID, and IPv6 (`Keep / Auto SLAAC / Static`, prefix length, gateway, and DNSv6)** per adapter.
  * Embedded 28px vertical **`v4 / v6` toggle** on the right side of every tab and the profile editor switches between IPv4 and IPv6 without expanding window width or conflicting with Edge Dock; existing IPv4-only `config.json` files load seamlessly (`ipv6_mode = keep`).
  * One-click **Restore DHCP** clears static IP, DNS, and VLAN back to DHCP, plus compact **`CMD`** and **`PS`** buttons in the Quick Switch header to spawn elevated `cmd.exe` or `powershell.exe` consoles instantly.
  * Gracefully warns when a NIC driver does not support VLAN tagging while still applying IP and DNS.
* **Dedicated Manual IPv4 / IPv6 / DNS Tab**
  * Directly configure any adapter's static IPv4/IPv6, subnet mask (`/24` or dotted decimal) / IPv6 prefix length, gateway, VLAN ID, and DNS without modifying your 6 saved presets, plus one-click **Read Current**.
* **Native Rust Win32 Dual-Stack Status Polling & Auto-Refresh**
  * Powered by a native **Rust core (`nettool_core` via PyO3 `abi3` + `windows-sys`)** calling `GetAdaptersAddresses(AF_UNSPEC)` and Windows Registry directly in milliseconds without spawning PowerShell.
  * Built-in **Auto-Refresh** (default 3s interval) with diff detection: skips redundant UI repaints when unchanged and instantly reflects link-up/down, DHCP changes, or external edits.
* **LAN Rapid Sweep (IPv4 ICMP+ARP & IPv6 NDP Discovery) + Offline OUI Vendor Lookup**
  * The Ping tab supports single IPv4/IPv6/hostname (including continuous Ping), single Class-C IPv4 ranges (`192.168.1.1-254`, `192.168.1.0/24`, strictly max 255 IPs), and **IPv6 NDP link-local neighbor discovery (`ff02::1` / `ndp`)** via Rust Win32 `GetIpNetTable2(AF_INET6)`.
  * Native GIL-free Rust thread pool combining **Windows `IcmpSendEcho` (200ms timeout) + `SendARP`** detects live IPv4 LAN devices even when ICMP is blocked by firewalls (`[在線 - 僅ARP]`).
  * Embedded **40,700+ offline IEEE SA OUI database** powered by Rust (`O(1)` lookup, lazy-loaded at runtime) with random/LAA MAC detection (`2/6/A/E` second nibble) and zero-recompile custom extension via `oui_custom.csv`.
* **Dual-Stack Tracert & GIL-Free Rust TCP Port Scanner**
  * Streaming IPv4/IPv6 `tracert` and high-concurrency Rust TCP connect / Windows `Test-NetConnection` port scanner, with protocol-aware one-click autofill for active IPv4/IPv6, Link-Local, gateway, and DNS across Ping, Tracert, and Port Scan.
* **Edge Docking & System Tray**
  * Snap to the left or right screen edge with auto-collapse hover strip, Always-on-Top toggle, and system tray quick switch.

### Requirements

* Windows 10 / Windows 11 (x64)
* Administrator privileges (auto-elevated via UAC when modifying NIC settings)
* From source: Python 3.10+, `PySide6-Essentials>=6.5`, and Rust toolchain (for `nettool_core`)

### Quick Start

#### 1. Prebuilt Binaries (Recommended)
Download either the standalone **`NetProfileSwitcher.exe`** or the LGPL-friendly portable **`NetProfileSwitcher-v4.10-win64-portable.zip`** from **[Releases](https://github.com/samissfox/NetProfileSwitcher/releases)** and place it in any folder. Configuration (`config.json`) and logs (`nettool.log`) are created alongside the executable.

#### 2. Build & Run from Source
```powershell
pip install -r requirements.txt maturin

# Build & install native Rust core (nettool_core)
cd rust\nettool_core
maturin develop --release
cd ..\..

# Run with UAC elevation
python main.py

# UI preview mode (no UAC elevation, mock backend, touches no real NICs)
python main.py --no-elevate --mock
```

### Custom Offline OUI Extension (`oui_custom.csv`)

Place a UTF-8 `oui_custom.csv` file next to `NetProfileSwitcher.exe` (or `main.py`). Entries in this file take precedence over the built-in database:

```csv
# First 6 hex digits (hyphens or colons allowed),Vendor Name
C0-56-E3,NVR Server
00:13:57,Main Entrance Controller
```

### Testing & Packaging

```powershell
# Run Rust core unit tests
cargo test --manifest-path rust\nettool_core\Cargo.toml --lib

# Run Python core & PySide6 headless automated tests (no real NIC required)
$env:QT_QPA_PLATFORM = "offscreen"
python -m pytest -v tests

# Build Rust core + standalone EXE + LGPL-friendly portable ZIP + SHA256 Authenticode signing
powershell -ExecutionPolicy Bypass -File .\build.ps1

# Sign with a commercial/corporate PFX certificate
powershell -ExecutionPolicy Bypass -File .\build.ps1 -CertPath .\codesign.pfx -CertPassword "your-password"
```

### Feedback & Support

Found a bug, NIC/VLAN driver quirk, feature idea, or missing hardware OUI prefix? Please open an issue at **[GitHub Issues](https://github.com/samissfox/NetProfileSwitcher/issues)** (include your app version, Windows build, and relevant `nettool.log` excerpts without sensitive data). See [CHANGELOG.md](CHANGELOG.md) for full release history.

### License

Licensed under the **[MIT License](LICENSE)**.
See [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md) for third-party component and dataset attributions (PySide6 / Qt 6 LGPL-3.0, Rust crates, IEEE SA OUI Registry, PyInstaller).
