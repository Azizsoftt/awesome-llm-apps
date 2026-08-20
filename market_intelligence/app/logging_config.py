"""Configuration de la journalisation.

Quatre fichiers distincts sont produits dans `logs/` :

* app.log        : evenements applicatifs generaux (niveau configure)
* errors.log     : uniquement les erreurs (ERROR et au-dela)
* collector.log  : activite des collectors
* ai.log         : appels a l'IA (jamais la cle API)

Un filtre de securite masque systematiquement toute valeur ressemblant a un
secret (cle API, mot de passe, token, cookie) avant ecriture.
"""

from __future__ import annotations

import logging
import logging.handlers
import re
from pathlib import Path

from app.config import settings

_LOG_FORMAT = "%(asctime)s | %(levelname)-8s | %(name)s | %(message)s"
_DATE_FORMAT = "%Y-%m-%d %H:%M:%S"

# Motifs de secrets a masquer dans les messages de log.
_SECRET_PATTERNS = [
    re.compile(r"(?i)(google_api_key|api[_-]?key|apikey)\s*[=:]\s*\S+"),
    re.compile(r"(?i)(password|passwd|pwd)\s*[=:]\s*\S+"),
    re.compile(r"(?i)(token|bearer|authorization)\s*[=:]\s*\S+"),
    re.compile(r"(?i)(cookie|session[_-]?id|set-cookie)\s*[=:]\s*\S+"),
    re.compile(r"AIza[0-9A-Za-z\-_]{10,}"),  # format des cles Google
]

_REDACTED = "***REDACTED***"


def redact(text: str) -> str:
    """Remplace toute portion sensible d'une chaine par un marqueur."""
    cleaned = text
    for pattern in _SECRET_PATTERNS:
        cleaned = pattern.sub(
            lambda match: (
                f"{match.group(1)}={_REDACTED}" if match.groups() else _REDACTED
            ),
            cleaned,
        )
    api_key = settings.google_api_key
    if api_key:
        cleaned = cleaned.replace(api_key, _REDACTED)
    return cleaned


class SecretFilter(logging.Filter):
    """Filtre qui nettoie les messages avant leur ecriture sur disque."""

    def filter(self, record: logging.LogRecord) -> bool:
        try:
            message = record.getMessage()
        except Exception:  # pragma: no cover - message non formatable
            return True
        safe = redact(message)
        if safe != message:
            record.msg = safe
            record.args = ()
        return True


def _file_handler(path: Path, level: int) -> logging.Handler:
    handler = logging.handlers.RotatingFileHandler(
        path, maxBytes=2_000_000, backupCount=3, encoding="utf-8"
    )
    handler.setLevel(level)
    handler.setFormatter(logging.Formatter(_LOG_FORMAT, _DATE_FORMAT))
    handler.addFilter(SecretFilter())
    return handler


_CONFIGURED = False


def setup_logging() -> None:
    """Installe les handlers ; l'appel est idempotent."""
    global _CONFIGURED
    if _CONFIGURED:
        return

    settings.ensure_directories()
    logs = settings.logs_dir
    level = getattr(logging, settings.log_level, logging.INFO)

    root = logging.getLogger()
    root.setLevel(level)

    console = logging.StreamHandler()
    console.setLevel(level)
    console.setFormatter(logging.Formatter(_LOG_FORMAT, _DATE_FORMAT))
    console.addFilter(SecretFilter())
    root.addHandler(console)

    root.addHandler(_file_handler(logs / "app.log", level))
    root.addHandler(_file_handler(logs / "errors.log", logging.ERROR))

    collector_logger = logging.getLogger("collector")
    collector_logger.addHandler(_file_handler(logs / "collector.log", logging.DEBUG))
    collector_logger.setLevel(logging.DEBUG)

    ai_logger = logging.getLogger("ai")
    ai_logger.addHandler(_file_handler(logs / "ai.log", logging.DEBUG))
    ai_logger.setLevel(logging.DEBUG)

    _CONFIGURED = True


def get_logger(name: str) -> logging.Logger:
    """Retourne un logger configure (installe la configuration si besoin)."""
    setup_logging()
    return logging.getLogger(name)
