"""Configuration commune aux tests.

Une base SQLite temporaire est utilisee : les tests ne touchent jamais
`data/market_intelligence.db`. La variable d'environnement est positionnee
avant tout import de l'application, car le moteur est cree au chargement.
"""

from __future__ import annotations

import os
import sys
import tempfile
from pathlib import Path

BASE_DIR = Path(__file__).resolve().parent.parent
if str(BASE_DIR) not in sys.path:
    sys.path.insert(0, str(BASE_DIR))

_TMP_DIR = tempfile.mkdtemp(prefix="mie-tests-")
os.environ["DATABASE_URL"] = f"sqlite:///{Path(_TMP_DIR) / 'test.db'}"
os.environ.setdefault("LOG_LEVEL", "WARNING")
# Les tests ne doivent jamais appeler un service externe.
os.environ["GOOGLE_API_KEY"] = ""

import pytest  # noqa: E402

from app.database.connection import SessionLocal, init_db  # noqa: E402
from app.services.product_service import ensure_reference_data  # noqa: E402


@pytest.fixture(scope="session", autouse=True)
def prepared_database():
    """Cree le schema et les donnees de reference une fois pour la session."""
    init_db()
    session = SessionLocal()
    try:
        ensure_reference_data(session)
    finally:
        session.close()
    yield


@pytest.fixture()
def db_session():
    """Session SQLAlchemy fermee automatiquement."""
    session = SessionLocal()
    try:
        yield session
    finally:
        session.close()


@pytest.fixture()
def client():
    """Client HTTP de test sur l'application FastAPI."""
    from fastapi.testclient import TestClient

    from app.main import app

    with TestClient(app) as test_client:
        yield test_client
