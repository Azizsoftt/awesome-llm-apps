"""Collector Facebook Marketplace - point d'extension respectueux des CGU.

Ce collector est volontairement decouple du reste du systeme : il peut etre
active, remplace ou supprime sans toucher a la base de donnees ni a l'interface.

Regles appliquees ici :

* aucun contournement de protection, de CAPTCHA ou de limitation technique ;
* aucune authentification avec le compte d'un utilisateur, aucun cookie stocke ;
* uniquement des donnees accessibles publiquement ou via une API officielle
  pour laquelle l'exploitant possede une autorisation ;
* respect du `robots.txt` et d'un delai minimal entre deux requetes.

Sans configuration explicite (`FACEBOOK_FEED_URL` ou une API officielle), le
collector se declare indisponible et le moteur poursuit avec les autres sources.
"""

from __future__ import annotations

import os
import time
from datetime import datetime, timezone
from typing import Any
from urllib.parse import urljoin, urlparse
from urllib.robotparser import RobotFileParser

import requests
from bs4 import BeautifulSoup

from app.collectors.base import BaseCollector, CollectorError, RawListing
from app.logging_config import get_logger

logger = get_logger("collector")

SOURCE_NAME = "facebook"

#: Delai minimal entre deux requetes HTTP, en secondes.
MIN_REQUEST_INTERVAL = 2.0
REQUEST_TIMEOUT = 20
USER_AGENT = "MarketIntelligenceEngine/1.0 (+contact: admin@example.local)"


class FacebookCollector(BaseCollector):
    """Collecte des annonces publiques d'une source compatible Marketplace.

    L'URL du flux (page publique autorisee, export officiel, API partenaire)
    est fournie par la variable d'environnement `FACEBOOK_FEED_URL`. Aucune
    valeur par defaut n'est codee en dur : sans autorisation explicite, le
    collector reste inactif.
    """

    name = SOURCE_NAME
    label = "Facebook Marketplace (source publique autorisee)"
    enabled_by_default = False

    def __init__(self, feed_url: str | None = None, session: requests.Session | None = None) -> None:
        self.feed_url = feed_url or os.getenv("FACEBOOK_FEED_URL", "").strip() or None
        self.session = session or requests.Session()
        self.session.headers.update({"User-Agent": USER_AGENT, "Accept-Language": "fr-FR,fr"})
        self._last_request_at = 0.0

    # -- Disponibilite ----------------------------------------------------

    def is_available(self) -> bool:
        """Le collector n'est utilisable que si une source licite est configuree."""
        return self.feed_url is not None

    def describe(self) -> dict[str, Any]:
        info = super().describe()
        info["configured"] = self.feed_url is not None
        info["notice"] = (
            "Necessite une source publique autorisee (variable FACEBOOK_FEED_URL). "
            "Aucun contournement de protection n'est effectue."
        )
        return info

    # -- Politesse HTTP ---------------------------------------------------

    def _respect_rate_limit(self) -> None:
        elapsed = time.monotonic() - self._last_request_at
        if elapsed < MIN_REQUEST_INTERVAL:
            time.sleep(MIN_REQUEST_INTERVAL - elapsed)
        self._last_request_at = time.monotonic()

    def _robots_allows(self, url: str) -> bool:
        """Verifie le `robots.txt` de la source avant toute requete."""
        parsed = urlparse(url)
        robots_url = f"{parsed.scheme}://{parsed.netloc}/robots.txt"
        parser = RobotFileParser()
        parser.set_url(robots_url)
        try:
            parser.read()
        except Exception as exc:  # robots.txt injoignable : on reste prudent
            logger.warning("[%s] robots.txt illisible (%s) : collecte annulee", self.name, exc)
            return False
        return parser.can_fetch(USER_AGENT, url)

    def _fetch(self, url: str) -> str:
        self._respect_rate_limit()
        response = self.session.get(url, timeout=REQUEST_TIMEOUT)
        if response.status_code == 429:
            raise CollectorError("Limitation de debit signalee par la source (429).")
        response.raise_for_status()
        return response.text

    # -- Analyse du contenu ----------------------------------------------

    def _parse(self, html: str, base_url: str) -> list[RawListing]:
        """Extrait les annonces d'une page publique.

        Le balisage attendu utilise les attributs `data-listing-*`, presents
        dans les exports et flux structures. Toute annonce incomplete est
        ignoree plutot que devinee.
        """
        soup = BeautifulSoup(html, "html.parser")
        listings: list[RawListing] = []

        for node in soup.select("[data-listing-id]"):
            external_id = (node.get("data-listing-id") or "").strip()
            title = (node.get("data-listing-title") or node.get_text(" ", strip=True))[:500]
            price_raw = (node.get("data-listing-price") or "").strip()
            if not external_id or not title or not price_raw:
                continue
            price = self._parse_price(price_raw)
            if price is None:
                continue

            href = node.get("data-listing-url") or ""
            listings.append(
                RawListing(
                    source=self.name,
                    external_id=external_id,
                    title=title,
                    description=(node.get("data-listing-description") or None),
                    price=price,
                    currency=(node.get("data-listing-currency") or "MAD"),
                    condition=(node.get("data-listing-condition") or None),
                    seller_name=(node.get("data-listing-seller") or None),
                    seller_type=(node.get("data-listing-seller-type") or None),
                    location=(node.get("data-listing-location") or None),
                    latitude=self._parse_float(node.get("data-listing-lat")),
                    longitude=self._parse_float(node.get("data-listing-lon")),
                    listing_url=urljoin(base_url, href) if href else None,
                    image_url=(node.get("data-listing-image") or None),
                    published_at=self._parse_date(node.get("data-listing-published")),
                )
            )
        return listings

    @staticmethod
    def _parse_price(raw: str) -> float | None:
        cleaned = (
            raw.replace(" ", "")
            .replace("\xa0", "")
            .replace(" ", "")
            .replace(",", ".")
        )
        digits = "".join(char for char in cleaned if char.isdigit() or char == ".")
        if not digits:
            return None
        try:
            value = float(digits)
        except ValueError:
            return None
        return value if value > 0 else None

    @staticmethod
    def _parse_float(raw: str | None) -> float | None:
        if not raw:
            return None
        try:
            return float(raw)
        except ValueError:
            return None

    @staticmethod
    def _parse_date(raw: str | None) -> datetime | None:
        if not raw:
            return None
        try:
            parsed = datetime.fromisoformat(raw.replace("Z", "+00:00"))
        except ValueError:
            return None
        if parsed.tzinfo is not None:
            parsed = parsed.astimezone(timezone.utc).replace(tzinfo=None)
        return parsed

    # -- Point d'entree ---------------------------------------------------

    def search(
        self,
        query: str,
        location: str | None = None,
        radius_km: int | None = None,
        **kwargs: Any,
    ) -> list[RawListing]:
        """Recherche des annonces publiques ; renvoie une liste vide si inactif."""
        if not self.is_available():
            logger.info(
                "[%s] collector inactif : aucune source autorisee configuree.", self.name
            )
            return []

        url = self.feed_url or ""
        if not self._robots_allows(url):
            logger.warning("[%s] collecte refusee par le robots.txt de la source.", self.name)
            return []

        try:
            html = self._fetch(url)
        except (requests.RequestException, CollectorError) as exc:
            # Une source indisponible ne doit jamais interrompre une recherche.
            logger.error("[%s] echec de la collecte : %s", self.name, exc)
            return []

        listings = self._parse(html, url)

        if location:
            wanted = location.strip().lower()
            listings = [
                item for item in listings if (item.location or "").strip().lower() == wanted
            ]
        listings = self._filter_by_price(
            listings, kwargs.get("min_price"), kwargs.get("max_price")
        )

        self._log_result(query, len(listings))
        return listings
