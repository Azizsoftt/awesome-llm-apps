"""Interface commune a tous les collectors de donnees de marche.

Un collector transforme une requete utilisateur en une liste de `RawListing`.
Aucune logique de base de donnees ni d'analyse ne doit s'y trouver : la
normalisation, la deduplication et l'analyse sont assurees en aval par les
services. Ajouter Avito ou Jumia revient donc a ecrire une seule classe.
"""

from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime
from typing import Any

from app.logging_config import get_logger

logger = get_logger("collector")


@dataclass(slots=True)
class RawListing:
    """Annonce brute renvoyee par un collector, avant normalisation."""

    source: str
    external_id: str
    title: str
    price: float
    currency: str = "MAD"
    description: str | None = None
    condition: str | None = None
    seller_name: str | None = None
    seller_type: str | None = None
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    listing_url: str | None = None
    image_url: str | None = None
    published_at: datetime | None = None
    extra: dict[str, Any] = field(default_factory=dict)

    def as_dict(self) -> dict[str, Any]:
        return asdict(self)


class CollectorError(RuntimeError):
    """Erreur non fatale levee par un collector."""


class BaseCollector:
    """Contrat que doit respecter chaque source de donnees.

    Sous-classes attendues : `DemoCollector`, `FacebookCollector`, et
    ulterieurement `AvitoCollector`, `JumiaCollector`, etc.
    """

    #: Identifiant stocke dans `listings.source`.
    name: str = "base"
    #: Libelle lisible affiche dans l'interface.
    label: str = "Source generique"
    #: Un collector indisponible est ignore silencieusement par le service.
    enabled_by_default: bool = False

    def search(
        self,
        query: str,
        location: str | None = None,
        radius_km: int | None = None,
        **kwargs: Any,
    ) -> list[RawListing]:
        """Recherche des annonces correspondant a `query`.

        Doit toujours renvoyer une liste (eventuellement vide) et ne jamais
        laisser echapper d'exception reseau vers l'appelant.
        """
        raise NotImplementedError

    def is_available(self) -> bool:
        """Indique si le collector peut etre utilise dans l'environnement courant."""
        return True

    def describe(self) -> dict[str, Any]:
        """Metadonnees exposees par l'API `/api/collectors`."""
        return {
            "name": self.name,
            "label": self.label,
            "available": self.is_available(),
        }

    # -- Utilitaires partages --------------------------------------------

    @staticmethod
    def _filter_by_price(
        listings: list[RawListing],
        min_price: float | None = None,
        max_price: float | None = None,
    ) -> list[RawListing]:
        """Filtre une liste d'annonces sur une fourchette de prix."""
        result = listings
        if min_price is not None:
            result = [item for item in result if item.price >= min_price]
        if max_price is not None:
            result = [item for item in result if item.price <= max_price]
        return result

    def _log_result(self, query: str, count: int) -> None:
        logger.info("[%s] requete=%r annonces=%d", self.name, query, count)
