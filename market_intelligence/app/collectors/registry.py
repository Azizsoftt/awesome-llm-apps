"""Registre des collectors : ajout d'une source sans modifier les services."""

from __future__ import annotations

from app.collectors.base import BaseCollector
from app.collectors.demo import DemoCollector
from app.collectors.facebook import FacebookCollector
from app.config import settings
from app.logging_config import get_logger

logger = get_logger("collector")

#: Table nom -> classe. Ajouter Avito ou Jumia se limite a une ligne ici.
COLLECTOR_CLASSES: dict[str, type[BaseCollector]] = {
    DemoCollector.name: DemoCollector,
    FacebookCollector.name: FacebookCollector,
}

_INSTANCES: dict[str, BaseCollector] = {}


def get_collector(name: str) -> BaseCollector | None:
    """Retourne une instance unique du collector demande."""
    key = name.strip().lower()
    if key in _INSTANCES:
        return _INSTANCES[key]
    collector_class = COLLECTOR_CLASSES.get(key)
    if collector_class is None:
        logger.warning("Collector inconnu : %s", name)
        return None
    instance = collector_class()
    _INSTANCES[key] = instance
    return instance


def get_enabled_collectors() -> list[BaseCollector]:
    """Collectors actifs et reellement disponibles, d'apres la configuration."""
    collectors: list[BaseCollector] = []
    for name in settings.enabled_collectors:
        collector = get_collector(name)
        if collector is None:
            continue
        if not collector.is_available():
            logger.info("Collector %s ignore : indisponible dans cet environnement.", name)
            continue
        collectors.append(collector)

    if not collectors:
        # Filet de securite : l'application reste utilisable en mode demo.
        fallback = get_collector(DemoCollector.name)
        if fallback is not None:
            logger.warning("Aucun collector actif : utilisation du jeu de demonstration.")
            collectors.append(fallback)
    return collectors


def available_collectors() -> list[dict[str, object]]:
    """Description de tous les collectors connus, pour l'API et l'interface."""
    return [collector_class().describe() for collector_class in COLLECTOR_CLASSES.values()]
