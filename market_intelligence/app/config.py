"""Chargement centralise de la configuration a partir des variables d'environnement.

Aucune valeur secrete n'est ecrite en dur dans le code : tout provient du
fichier `.env` (non versionne) ou de l'environnement du systeme.
"""

from __future__ import annotations

import os
from dataclasses import dataclass, field
from functools import lru_cache
from pathlib import Path

from dotenv import load_dotenv

# Racine du projet : market_intelligence/
BASE_DIR = Path(__file__).resolve().parent.parent

# Charge le .env s'il existe ; sinon on se rabat sur les variables systeme.
load_dotenv(BASE_DIR / ".env")


def _get_bool(name: str, default: bool = False) -> bool:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    return raw.strip().lower() in {"1", "true", "yes", "on", "oui"}


def _get_int(name: str, default: int) -> int:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return default
    try:
        return int(raw)
    except ValueError:
        return default


def _get_list(name: str, default: list[str]) -> list[str]:
    raw = os.getenv(name)
    if raw is None or raw.strip() == "":
        return list(default)
    return [item.strip() for item in raw.split(",") if item.strip()]


@dataclass(frozen=True)
class Settings:
    """Configuration applicative immuable."""

    base_dir: Path = BASE_DIR
    data_dir: Path = BASE_DIR / "data"
    logs_dir: Path = BASE_DIR / "logs"

    database_url: str = os.getenv("DATABASE_URL", "sqlite:///data/market_intelligence.db")

    app_host: str = os.getenv("APP_HOST", "127.0.0.1")
    app_port: int = _get_int("APP_PORT", 8000)
    app_reload: bool = _get_bool("APP_RELOAD", False)

    log_level: str = os.getenv("LOG_LEVEL", "INFO").upper()

    default_currency: str = os.getenv("DEFAULT_CURRENCY", "MAD")
    default_country: str = os.getenv("DEFAULT_COUNTRY", "Morocco")
    default_city: str = os.getenv("DEFAULT_CITY", "Casablanca")
    default_radius_km: int = _get_int("DEFAULT_RADIUS_KM", 10)

    enabled_collectors: list[str] = field(
        default_factory=lambda: _get_list("ENABLED_COLLECTORS", ["demo"])
    )

    gemini_model: str = os.getenv("GEMINI_MODEL", "gemini-2.0-flash")
    ai_cache_ttl_hours: int = _get_int("AI_CACHE_TTL_HOURS", 24)

    @property
    def google_api_key(self) -> str | None:
        """Cle Gemini lue a la demande (jamais journalisee, jamais exposee)."""
        key = os.getenv("GOOGLE_API_KEY", "").strip()
        return key or None

    @property
    def ai_enabled(self) -> bool:
        return self.google_api_key is not None

    @property
    def sqlite_path(self) -> Path:
        """Chemin absolu du fichier SQLite deduit de `database_url`."""
        url = self.database_url
        if not url.startswith("sqlite"):
            # Autre moteur : pas de fichier local a preparer.
            return self.data_dir / "market_intelligence.db"
        raw_path = url.split("///", 1)[-1]
        path = Path(raw_path)
        if not path.is_absolute():
            path = self.base_dir / path
        return path

    def ensure_directories(self) -> None:
        """Cree les repertoires necessaires au premier demarrage."""
        self.data_dir.mkdir(parents=True, exist_ok=True)
        self.logs_dir.mkdir(parents=True, exist_ok=True)
        self.sqlite_path.parent.mkdir(parents=True, exist_ok=True)


@lru_cache(maxsize=1)
def get_settings() -> Settings:
    """Retourne l'instance unique de configuration."""
    instance = Settings()
    instance.ensure_directories()
    return instance


settings = get_settings()
