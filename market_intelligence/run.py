"""Point d'entree du Market Intelligence Engine.

Usage ::

    python run.py

L'application est ensuite disponible sur http://127.0.0.1:8000
"""

from __future__ import annotations

import sys
from pathlib import Path

# Permet de lancer `python run.py` depuis n'importe quel repertoire.
BASE_DIR = Path(__file__).resolve().parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

import uvicorn  # noqa: E402

from app.config import settings  # noqa: E402
from app.database.connection import init_db, session_scope  # noqa: E402
from app.logging_config import get_logger, setup_logging  # noqa: E402
from app.services.product_service import ensure_reference_data  # noqa: E402


def bootstrap() -> None:
    """Prepare les repertoires, la base de donnees et les donnees de reference."""
    setup_logging()
    logger = get_logger(__name__)

    settings.ensure_directories()
    init_db()
    with session_scope() as db:
        ensure_reference_data(db)

    logger.info("Base de donnees : %s", settings.sqlite_path)
    if not settings.ai_enabled:
        logger.warning("GOOGLE_API_KEY absente : mode statistique seul (AI Analysis unavailable).")


def main() -> None:
    bootstrap()
    print(f"\n  Market Intelligence Engine")
    print(f"  http://{settings.app_host}:{settings.app_port}\n")
    uvicorn.run(
        "app.main:app",
        host=settings.app_host,
        port=settings.app_port,
        reload=settings.app_reload,
        log_level=settings.log_level.lower(),
    )


if __name__ == "__main__":
    main()
