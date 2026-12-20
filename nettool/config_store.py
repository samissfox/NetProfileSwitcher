"""讀寫執行檔同目錄的 config.json。"""

from __future__ import annotations

import json
import os
import sys
from pathlib import Path

from .models import AppConfig, default_config


_EXPECTED_PROFILE_IDS = frozenset(range(1, 7))


class ConfigError(Exception):
    """設定檔無法讀取或寫入。原檔不會被覆蓋。"""


def app_dir() -> Path:
    if getattr(sys, "frozen", False):
        return Path(sys.executable).resolve().parent
    return Path(__file__).resolve().parent.parent


def config_file(base: Path | None = None) -> Path:
    return (base or app_dir()) / "config.json"


def load_config(base: Path | None = None) -> AppConfig:
    path = config_file(base)
    if not path.exists():
        config = default_config()
        try:
            save_config(config, base)
        except OSError as exc:
            raise ConfigError(f"無法建立設定檔：{exc}") from exc
        return config

    try:
        raw = json.loads(path.read_text(encoding="utf-8-sig"))
        config = AppConfig.from_dict(raw)
    except (OSError, UnicodeError, json.JSONDecodeError, ValueError, TypeError) as exc:
        raise ConfigError(f"{path.name} 無法讀取（{exc}）。程式改用預設組別，沒有覆寫原檔。") from exc

    present: set[int] = set()
    profiles_raw = raw.get("profiles") if isinstance(raw, dict) else None
    if isinstance(profiles_raw, list):
        for item in profiles_raw:
            if isinstance(item, dict) and "id" in item:
                try:
                    present.add(int(item["id"]))
                except (TypeError, ValueError):
                    continue
    if present != _EXPECTED_PROFILE_IDS:
        save_config(config, base)
    return config


def save_config(config: AppConfig, base: Path | None = None) -> None:
    path = config_file(base)
    payload = json.dumps(config.to_dict(), ensure_ascii=False, indent=2) + "\n"
    if path.exists():
        try:
            if path.read_text(encoding="utf-8") == payload:
                return
        except OSError:
            pass
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    try:
        temporary.write_text(payload, encoding="utf-8")
        os.replace(temporary, path)
    except OSError:
        try:
            temporary.unlink(missing_ok=True)
        except OSError:
            pass
        raise
