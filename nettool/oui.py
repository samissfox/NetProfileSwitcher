# -*- coding: utf-8 -*-
"""完全離線的 MAC 位址前綴（OUI）廠牌辨識模組。

查詢順序（皆為 O(1) HashMap 查詢）：
  1. 執行檔同目錄下外掛 oui_custom.csv（若存在，優先採用）
  2. 隨機 MAC 偵測：MAC 第 2 碼為 2 / 6 / A / E（Local Administered Bit = 1）
     → 回傳「隨機MAC/虛擬網卡」
  3. 內建完整官方 IEEE OUI 離線資料庫（40,000+ 筆前綴，含精簡廠牌名稱與台灣弱電／網通／NAS／PC 設備）
  4. 查無資料 → 回傳「未知廠牌」
"""
from __future__ import annotations

import csv
import re
from pathlib import Path
from typing import Mapping

from .config_store import app_dir

RANDOM_MAC_LABEL = "隨機MAC/虛擬網卡"
UNKNOWN_VENDOR_LABEL = "未知廠牌"

_LAA_SECOND_NIBBLES = frozenset({"2", "6", "A", "E"})
_NON_HEX_SEP_RE = re.compile(r"[:\-\.\s]+")
_HEX6_RE = re.compile(r"^[0-9A-F]{6}$")
_HEX12_RE = re.compile(r"^[0-9A-F]{12}$")

_BUILTIN_OUI_DB: dict[str, str] | None = None
_CUSTOM_OUI_DB: dict[str, str] = {}
_CUSTOM_LOADED = False


def get_builtin_oui_db() -> dict[str, str]:
    """延遲匯入並解壓完整官方 IEEE OUI 資料庫（首次查詢才載入，加快主程式啟動速度）。"""
    global _BUILTIN_OUI_DB
    if _BUILTIN_OUI_DB is None:
        from ._oui_data import load_ieee_oui_db

        db = load_ieee_oui_db()
        db.pop("000000", None)  # 排除 00:00:00 保留/無效前綴
        _BUILTIN_OUI_DB = db
    return _BUILTIN_OUI_DB


def __getattr__(name: str):
    if name == "BUILTIN_OUI_DB":
        return get_builtin_oui_db()
    raise AttributeError(f"module {__name__!r} has no attribute {name!r}")


def normalize_mac(mac: str) -> str:
    """去除冒號、連字號、點與空白並轉大寫。"""
    return _NON_HEX_SEP_RE.sub("", (mac or "").strip()).upper()


def format_mac(mac: str) -> str:
    """將 12 碼 MAC 格式化為 XX-XX-XX-XX-XX-XX；格式不足時回傳正規化字串。"""
    cleaned = normalize_mac(mac)
    if _HEX12_RE.fullmatch(cleaned):
        return "-".join(cleaned[i : i + 2] for i in range(0, 12, 2))
    return (mac or "").strip().upper()


def is_random_mac(mac: str) -> bool:
    """檢查 MAC 第 2 個字元是否為 2 / 6 / A / E（Local Administered Bit = 1）。"""
    cleaned = normalize_mac(mac)
    if len(cleaned) < 6 or not _HEX6_RE.fullmatch(cleaned[:6]):
        return False
    return cleaned[1] in _LAA_SECOND_NIBBLES


def custom_oui_path(base: Path | None = None) -> Path:
    return (base or app_dir()) / "oui_custom.csv"


def load_custom_oui(path: Path | None = None) -> dict[str, str]:
    """讀取外掛 oui_custom.csv（格式：前6碼,廠牌名稱），不存在時回傳空 dict。"""
    target = path or custom_oui_path()
    if not target.is_file():
        return {}
    loaded: dict[str, str] = {}
    try:
        with target.open("r", encoding="utf-8-sig", newline="") as fh:
            for row in csv.reader(fh):
                if not row or len(row) < 2:
                    continue
                first = row[0].strip()
                if not first or first.startswith("#"):
                    continue
                oui = normalize_mac(first)[:6]
                vendor = row[1].strip()
                if _HEX6_RE.fullmatch(oui) and vendor:
                    loaded[oui] = vendor
    except OSError:
        return {}
    return loaded


def reload_custom_oui(path: Path | None = None) -> int:
    """重新載入執行檔同目錄的 oui_custom.csv，回傳成功載入筆數。"""
    global _CUSTOM_OUI_DB, _CUSTOM_LOADED
    _CUSTOM_OUI_DB = load_custom_oui(path)
    _CUSTOM_LOADED = True
    return len(_CUSTOM_OUI_DB)


def _ensure_custom_loaded() -> None:
    if not _CUSTOM_LOADED:
        reload_custom_oui()


def lookup_vendor(mac: str, *, custom_db: Mapping[str, str] | None = None) -> str:
    """依 MAC 位址查詢廠牌名稱（O(1)）。"""
    cleaned = normalize_mac(mac)
    if len(cleaned) < 6:
        return UNKNOWN_VENDOR_LABEL
    oui = cleaned[:6]
    if not _HEX6_RE.fullmatch(oui):
        return UNKNOWN_VENDOR_LABEL

    if custom_db is None:
        _ensure_custom_loaded()
        custom_map: Mapping[str, str] = _CUSTOM_OUI_DB
    else:
        custom_map = custom_db

    # 1. 外掛自訂表優先
    custom_hit = custom_map.get(oui)
    if custom_hit:
        return custom_hit

    # 2. Local Administered Bit = 1（第 2 碼為 2/6/A/E）
    if oui[1] in _LAA_SECOND_NIBBLES:
        return RANDOM_MAC_LABEL

    # 3. 內建完整官方 IEEE OUI 資料庫（首次存取才解壓）
    return get_builtin_oui_db().get(oui, UNKNOWN_VENDOR_LABEL)
