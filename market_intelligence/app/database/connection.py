"""Connexion SQLite, session factory et initialisation automatique du schema."""

from __future__ import annotations

import sqlite3
from collections.abc import Generator, Iterator
from contextlib import contextmanager

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.orm import DeclarativeBase, Session, sessionmaker

from app.config import settings
from app.logging_config import get_logger

logger = get_logger(__name__)


class Base(DeclarativeBase):
    """Classe de base declarative pour tous les modeles ORM."""


def _build_engine() -> Engine:
    """Cree le moteur SQLAlchemy pointant sur le fichier SQLite local."""
    settings.ensure_directories()
    url = settings.database_url
    connect_args: dict[str, object] = {}
    if url.startswith("sqlite"):
        # Le fichier est resolu en chemin absolu pour eviter toute ambiguite
        # selon le repertoire de lancement.
        url = f"sqlite:///{settings.sqlite_path}"
        connect_args = {"check_same_thread": False, "timeout": 30}
    return create_engine(url, echo=False, future=True, connect_args=connect_args)


engine: Engine = _build_engine()

SessionLocal = sessionmaker(bind=engine, autoflush=False, autocommit=False, future=True)


@event.listens_for(engine, "connect")
def _configure_sqlite(dbapi_connection, connection_record) -> None:  # noqa: ANN001
    """Active les contraintes de cle etrangere et le mode WAL sur SQLite."""
    if not isinstance(dbapi_connection, sqlite3.Connection):
        return
    cursor = dbapi_connection.cursor()
    try:
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
    finally:
        cursor.close()


def init_db() -> None:
    """Cree le fichier SQLite et toutes les tables si elles n'existent pas."""
    # L'import est local pour garantir que les modeles sont enregistres sur
    # `Base.metadata` avant l'appel a `create_all`.
    from app.database import models  # noqa: F401  (effet de bord voulu)

    Base.metadata.create_all(bind=engine)
    logger.info("Base de donnees prete : %s", settings.sqlite_path)


def get_db() -> Generator[Session, None, None]:
    """Dependance FastAPI : fournit une session fermee automatiquement."""
    db = SessionLocal()
    try:
        yield db
    finally:
        db.close()


@contextmanager
def session_scope() -> Iterator[Session]:
    """Contexte transactionnel : commit en sortie, rollback en cas d'erreur."""
    db = SessionLocal()
    try:
        yield db
        db.commit()
    except Exception:
        db.rollback()
        raise
    finally:
        db.close()
