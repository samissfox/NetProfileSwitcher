"""把套用過程寫到執行檔旁的 nettool.log。"""

from __future__ import annotations

import logging
from logging.handlers import RotatingFileHandler

from .config_store import app_dir

_READY = False


def get_logger() -> logging.Logger:
    global _READY
    logger = logging.getLogger("nettool")
    if _READY:
        return logger
    logger.setLevel(logging.INFO)
    logger.propagate = False
    try:
        path = app_dir() / "nettool.log"
        path.parent.mkdir(parents=True, exist_ok=True)
        handler = RotatingFileHandler(
            path,
            maxBytes=512_000,
            backupCount=1,
            encoding="utf-8",
        )
        handler.setFormatter(logging.Formatter("%(asctime)s %(levelname)s %(message)s"))
        logger.addHandler(handler)
    except OSError:
        pass
    _READY = True
    return logger
