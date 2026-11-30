"""Bounded diagnostic logs; never log audio samples or packet payloads."""
import json
import logging
from logging.handlers import RotatingFileHandler
import os
from pathlib import Path
import platform
import threading

_lock = threading.Lock()


def log_path():
    override = os.environ.get("LANTALK_LOG_DIR")
    root = Path(override).expanduser() if override else (
        Path.home() / "Library/Logs/LanTalk" if platform.system() == "Darwin" else Path.home() / ".lantalk/logs")
    return root / "lantalk.log"


def event(kind, **fields):
    logger = logging.getLogger("lantalk.diagnostics")
    with _lock:
        if not logger.handlers:
            logger.setLevel(logging.INFO)
            logger.propagate = False
            try:
                path = log_path()
                path.parent.mkdir(parents=True, exist_ok=True)
                handler = RotatingFileHandler(path, maxBytes=1024 * 1024, backupCount=3, encoding="utf-8")
            except OSError:
                handler = logging.StreamHandler()
            handler.setFormatter(logging.Formatter("%(asctime)s %(message)s"))
            logger.addHandler(handler)
    logger.info(json.dumps(dict(event=kind, **fields), ensure_ascii=False, default=str))


def connection_health(now, started, last_control, last_media):
    """Never hang up on media loss alone while reliable control stays alive."""
    control_age = now - last_control
    media_age = now - (last_media or started)
    if control_age >= 30 and media_age >= 30:
        raise TimeoutError("제어·음성 연결 모두 30초 이상 응답 없음")
    if media_age >= 3:
        return "음성 수신 지연 — 연결 유지/복구 대기"
    if control_age >= 5:
        return "제어 응답 지연 — 음성 통화 유지"
    return ""
