# -*- coding: utf-8 -*-
"""完全離線的 MAC 位址前綴（OUI）廠牌辨識模組（由 Rust nettool_core 驅動）。

查詢順序（皆為 O(1) HashMap 查詢）：
  1. 執行檔同目錄下外掛 oui_custom.csv（若存在，優先採用）
  2. 隨機 MAC 偵測：MAC 第 2 碼為 2 / 6 / A / E（Local Administered Bit = 1）
     → 回傳「隨機MAC/虛擬網卡」
  3. 內建完整官方 IEEE SA OUI 離線資料庫（40,000+ 筆前綴，含精簡廠牌名稱與台灣弱電／網通／NAS／PC 設備）
  4. 查無資料 → 回傳「未知廠牌」
"""
from __future__ import annotations

from pathlib import Path
from typing import Mapping

import nettool_core

from .config_store import app_dir

RANDOM_MAC_LABEL: str = nettool_core.RANDOM_MAC_LABEL
UNKNOWN_VENDOR_LABEL: str = nettool_core.UNKNOWN_VENDOR_LABEL

_BUILTIN_OUI_DB: dict[str, str] | None = None
_CUSTOM_OUI_DB: dict[str, str] = {}
_CUSTOM_LOADED = False


def get_builtin_oui_db() -> dict[str, str]:
    """回傳內建官方 IEEE OUI 字典（首次存取時由 Rust 端匯出並快取）。"""
    global _BUILTIN_OUI_DB
    if _BUILTIN_OUI_DB is None:
        _BUILTIN_OUI_DB = dict(nettool_core.builtin_oui_dict())
    return _BUILTIN_OUI_DB


def __getattr__(name: str):
    if name == "BUILTIN_OUI_DB":
        return get_builtin_oui_db()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def normalize_mac(mac: str) -> str:
    """去除冒號、連字號、點與空白並轉大寫。"""
    return nettool_core.normalize_mac(mac or "")


def format_mac(mac: str) -> str:
    """將 12 碼 MAC 格式化為 XX-XX-XX-XX-XX-XX；格式不足時回傳正規化字串。"""
    return nettool_core.format_mac(mac or "")


def is_random_mac(mac: str) -> bool:
    """檢查 MAC 第 2 個字元是否為 2 / 6 / A / E（Local Administered Bit = 1）。"""
    return bool(nettool_core.is_random_mac(mac or ""))


def custom_oui_path(base: Path | None = None) -> Path:
    return (base or app_dir()) / "oui_custom.csv"


def load_custom_oui(path: Path | None = None) -> dict[str, str]:
    """讀取外掛 oui_custom.csv（格式：前6碼,廠牌名稱），不存在時回傳空 dict。"""
    target = path or custom_oui_path()
    if not target.is_file():
        return {}
    return dict(nettool_core.load_custom_oui_file(str(target)))


def reload_custom_oui(path: Path | None = None) -> int:
    """重新載入執行檔同目錄的 oui_custom.csv 並同步至 Rust 核心，回傳成功載入筆數。"""
    global _CUSTOM_OUI_DB, _CUSTOM_LOADED
    _CUSTOM_OUI_DB = load_custom_oui(path)
    _CUSTOM_LOADED = True
    return int(nettool_core.set_custom_oui_map(_CUSTOM_OUI_DB))


def _ensure_custom_loaded() -> None:
    if not _CUSTOM_LOADED:
        reload_custom_oui()


def lookup_vendor(mac: str, *, custom_db: Mapping[str, str] | None = None) -> str:
    """依 MAC 位址查詢廠牌名稱（由 Rust O(1) HashMap 執行）。"""
    if custom_db is None:
        _ensure_custom_loaded()
        return nettool_core.lookup_vendor(mac or "", None)
    return nettool_core.lookup_vendor(mac or "", dict(custom_db))
