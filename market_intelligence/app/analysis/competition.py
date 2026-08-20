"""Analyse de la concurrence sur un marche donne.

Le score final, de 0 a 100, agrege quatre signaux :

* le volume d'annonces (plus il y en a, plus la concurrence est forte) ;
* le nombre de vendeurs distincts (offre concentree ou fragmentee) ;
* la repetition des memes produits ;
* la dispersion des prix (un marche resserre est plus concurrentiel).
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Sequence

from app.services.normalization import normalized_name

LOW = "LOW"
MEDIUM = "MEDIUM"
HIGH = "HIGH"

#: Seuils de passage d'un niveau a l'autre.
LEVEL_THRESHOLDS = ((40.0, LOW), (70.0, MEDIUM))

#: Ponderation de chaque signal dans le score global.
WEIGHTS = {
    "volume": 0.35,
    "sellers": 0.25,
    "repetition": 0.20,
    "dispersion": 0.20,
}

#: Nombre d'annonces au-dela duquel le marche est considere sature.
SATURATION_LISTINGS = 120
#: Nombre de vendeurs au-dela duquel l'offre est consideree tres fragmentee.
SATURATION_SELLERS = 60


@dataclass(slots=True)
class CompetitionResult:
    """Resultat de l'analyse concurrentielle."""

    score: float = 0.0
    level: str = LOW
    total_listings: int = 0
    unique_sellers: int = 0
    professional_sellers: int = 0
    listings_per_seller: float = 0.0
    repetition_rate: float = 0.0
    price_dispersion: float = 0.0
    demand_score: float = 0.0
    top_sellers: list[dict[str, Any]] = field(default_factory=list)
    components: dict[str, float] = field(default_factory=dict)
    summary: str = ""

    def as_dict(self) -> dict[str, Any]:
        return {
            "score": round(self.score, 2),
            "level": self.level,
            "total_listings": self.total_listings,
            "unique_sellers": self.unique_sellers,
            "professional_sellers": self.professional_sellers,
            "listings_per_seller": round(self.listings_per_seller, 2),
            "repetition_rate": round(self.repetition_rate, 4),
            "price_dispersion": round(self.price_dispersion, 4),
            "demand_score": round(self.demand_score, 2),
            "top_sellers": self.top_sellers,
            "components": {key: round(value, 2) for key, value in self.components.items()},
            "summary": self.summary,
        }


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def level_from_score(score: float) -> str:
    """Traduit un score numerique en niveau LOW / MEDIUM / HIGH."""
    for threshold, label in LEVEL_THRESHOLDS:
        if score < threshold:
            return label
    return HIGH


def _volume_component(total: int) -> float:
    """Plus le nombre d'annonces est eleve, plus la concurrence est forte."""
    return _clamp(total / SATURATION_LISTINGS * 100)


def _sellers_component(unique_sellers: int) -> float:
    """Beaucoup de vendeurs differents = marche disperse et concurrentiel."""
    return _clamp(unique_sellers / SATURATION_SELLERS * 100)


def _repetition_component(listings: Sequence[Any]) -> tuple[float, float]:
    """Mesure la proportion d'annonces portant sur un produit deja propose."""
    if not listings:
        return 0.0, 0.0
    signatures = [normalized_name(getattr(item, "title", "")) for item in listings]
    signatures = [signature for signature in signatures if signature]
    if not signatures:
        return 0.0, 0.0
    distinct = len(set(signatures))
    repetition_rate = 1 - (distinct / len(signatures))
    return _clamp(repetition_rate * 100), repetition_rate


def _dispersion_component(prices: Sequence[float]) -> tuple[float, float]:
    """Un ecart-type faible signale des prix alignes, donc une forte concurrence."""
    if len(prices) < 2:
        return 0.0, 0.0
    mean = statistics.fmean(prices)
    if mean <= 0:
        return 0.0, 0.0
    coefficient = statistics.pstdev(prices) / mean
    # 0 % de dispersion -> 100 points ; 40 % ou plus -> 0 point.
    score = _clamp((1 - min(coefficient, 0.40) / 0.40) * 100)
    return score, coefficient


def estimate_demand(listings: Sequence[Any], competition_score: float) -> float:
    """Estime une demande relative a partir de la fraicheur des annonces.

    Faute de donnees de vente reelles, on utilise deux indices observables :
    la proportion d'annonces recentes (marche actif) et une concurrence
    elevee, qui traduit generalement un produit recherche.
    """
    if not listings:
        return 0.0
    dates = [
        getattr(item, "published_at", None) or getattr(item, "scraped_at", None)
        for item in listings
    ]
    dates = [date for date in dates if date is not None]
    if not dates:
        return _clamp(competition_score * 0.6)

    newest = max(dates)
    recent = sum(1 for date in dates if (newest - date).days <= 14)
    freshness = recent / len(dates)
    return _clamp(freshness * 60 + competition_score * 0.4)


def _top_sellers(listings: Sequence[Any], limit: int = 5) -> list[dict[str, Any]]:
    """Vendeurs les plus presents, avec leur prix moyen."""
    grouped: dict[str, list[float]] = {}
    for item in listings:
        seller = (getattr(item, "seller_name", None) or "").strip()
        price = getattr(item, "price", None)
        if not seller or price is None:
            continue
        grouped.setdefault(seller, []).append(float(price))

    ranked = sorted(grouped.items(), key=lambda entry: len(entry[1]), reverse=True)
    return [
        {
            "seller_name": seller,
            "listings": len(prices),
            "average_price": round(statistics.fmean(prices), 2),
        }
        for seller, prices in ranked[:limit]
    ]


def analyze_competition(listings: Sequence[Any]) -> CompetitionResult:
    """Calcule le niveau de concurrence d'un ensemble d'annonces."""
    if not listings:
        return CompetitionResult(summary="Aucune annonce disponible pour cette recherche.")

    prices = [
        float(getattr(item, "price"))
        for item in listings
        if getattr(item, "price", None) is not None
    ]
    sellers = {
        (getattr(item, "seller_name", None) or "").strip().lower()
        for item in listings
        if (getattr(item, "seller_name", None) or "").strip()
    }
    professionals = {
        (getattr(item, "seller_name", None) or "").strip().lower()
        for item in listings
        if getattr(item, "seller_type", None) == "professional"
        and (getattr(item, "seller_name", None) or "").strip()
    }

    volume_score = _volume_component(len(listings))
    sellers_score = _sellers_component(len(sellers))
    repetition_score, repetition_rate = _repetition_component(listings)
    dispersion_score, dispersion = _dispersion_component(prices)

    components = {
        "volume": volume_score,
        "sellers": sellers_score,
        "repetition": repetition_score,
        "dispersion": dispersion_score,
    }
    score = _clamp(sum(components[key] * weight for key, weight in WEIGHTS.items()))
    level = level_from_score(score)
    demand = estimate_demand(listings, score)

    summaries = {
        LOW: "Concurrence faible : peu d'offres comparables, marge de negociation elevee.",
        MEDIUM: "Concurrence moderee : offre presente mais differenciation encore possible.",
        HIGH: "Concurrence forte : nombreuses annonces et prix alignes, marges reduites.",
    }

    return CompetitionResult(
        score=score,
        level=level,
        total_listings=len(listings),
        unique_sellers=len(sellers),
        professional_sellers=len(professionals),
        listings_per_seller=len(listings) / len(sellers) if sellers else float(len(listings)),
        repetition_rate=repetition_rate,
        price_dispersion=dispersion,
        demand_score=demand,
        top_sellers=_top_sellers(listings),
        components=components,
        summary=summaries[level],
    )
