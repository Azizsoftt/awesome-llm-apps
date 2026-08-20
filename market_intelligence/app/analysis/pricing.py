"""Analyse statistique des prix.

Toutes les valeurs financieres affichees par l'application sont calculees ici,
en Python. L'IA n'intervient qu'en aval, pour interpreter ces chiffres.
"""

from __future__ import annotations

import statistics
from dataclasses import dataclass, field
from typing import Any, Iterable, Sequence

from app.services.normalization import product_signature

#: Nombre de classes de l'histogramme de distribution des prix.
DEFAULT_BINS = 8


@dataclass(slots=True)
class PriceBucket:
    """Une classe de l'histogramme des prix."""

    lower: float
    upper: float
    count: int

    @property
    def label(self) -> str:
        return f"{self.lower:,.0f} - {self.upper:,.0f}".replace(",", " ")

    def as_dict(self) -> dict[str, Any]:
        return {
            "lower": round(self.lower, 2),
            "upper": round(self.upper, 2),
            "count": self.count,
            "label": self.label,
        }


@dataclass(slots=True)
class PriceStats:
    """Resume statistique complet d'un ensemble d'annonces."""

    total_listings: int = 0
    unique_sellers: int = 0
    min_price: float | None = None
    max_price: float | None = None
    average_price: float | None = None
    median_price: float | None = None
    std_deviation: float | None = None
    percentile_25: float | None = None
    percentile_75: float | None = None
    estimated_market_price: float | None = None
    most_common_range: str | None = None
    currency: str = "MAD"
    distribution: list[PriceBucket] = field(default_factory=list)
    price_by_city: dict[str, dict[str, float]] = field(default_factory=dict)
    price_history: list[dict[str, Any]] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        def rounded(value: float | None) -> float | None:
            return round(value, 2) if value is not None else None

        return {
            "total_listings": self.total_listings,
            "unique_sellers": self.unique_sellers,
            "min_price": rounded(self.min_price),
            "max_price": rounded(self.max_price),
            "average_price": rounded(self.average_price),
            "median_price": rounded(self.median_price),
            "std_deviation": rounded(self.std_deviation),
            "percentile_25": rounded(self.percentile_25),
            "percentile_75": rounded(self.percentile_75),
            "estimated_market_price": rounded(self.estimated_market_price),
            "most_common_range": self.most_common_range,
            "currency": self.currency,
            "distribution": [bucket.as_dict() for bucket in self.distribution],
            "price_by_city": self.price_by_city,
            "price_history": self.price_history,
        }


def _prices_of(listings: Iterable[Any]) -> list[float]:
    """Extrait les prix strictement positifs d'un ensemble d'annonces."""
    prices: list[float] = []
    for listing in listings:
        price = getattr(listing, "price", None)
        if price is None and isinstance(listing, dict):
            price = listing.get("price")
        if price is None:
            continue
        try:
            value = float(price)
        except (TypeError, ValueError):
            continue
        if value > 0:
            prices.append(value)
    return prices


def percentile(values: Sequence[float], fraction: float) -> float | None:
    """Percentile par interpolation lineaire (fraction entre 0.0 et 1.0)."""
    if not values:
        return None
    ordered = sorted(values)
    if len(ordered) == 1:
        return ordered[0]
    position = fraction * (len(ordered) - 1)
    lower_index = int(position)
    upper_index = min(lower_index + 1, len(ordered) - 1)
    weight = position - lower_index
    return ordered[lower_index] * (1 - weight) + ordered[upper_index] * weight


def remove_outliers(prices: Sequence[float]) -> list[float]:
    """Ecarte les valeurs aberrantes par la methode de l'ecart interquartile.

    Un lot de 10 annonces a 3 000 DH et une annonce a 90 000 DH ne doit pas
    deformer le prix de marche estime.
    """
    if len(prices) < 5:
        return list(prices)
    q1 = percentile(prices, 0.25)
    q3 = percentile(prices, 0.75)
    if q1 is None or q3 is None:
        return list(prices)
    iqr = q3 - q1
    if iqr <= 0:
        return list(prices)
    lower = q1 - 1.5 * iqr
    upper = q3 + 1.5 * iqr
    filtered = [price for price in prices if lower <= price <= upper]
    return filtered or list(prices)


def build_distribution(prices: Sequence[float], bins: int = DEFAULT_BINS) -> list[PriceBucket]:
    """Construit l'histogramme des prix."""
    if not prices:
        return []
    low = min(prices)
    high = max(prices)
    if high <= low:
        return [PriceBucket(lower=low, upper=high, count=len(prices))]

    bins = max(1, min(bins, len(set(prices))))
    width = (high - low) / bins
    buckets = [PriceBucket(lower=low + index * width, upper=low + (index + 1) * width, count=0)
               for index in range(bins)]
    for price in prices:
        index = int((price - low) / width)
        index = min(index, bins - 1)
        buckets[index].count += 1
    return buckets


def most_common_range(buckets: Sequence[PriceBucket]) -> str | None:
    """Retourne la fourchette de prix la plus representee, ex. '2 900 - 3 200 DH'."""
    if not buckets:
        return None
    best = max(buckets, key=lambda bucket: bucket.count)
    if best.count == 0:
        return None
    return best.label


def estimate_market_price(prices: Sequence[float]) -> float | None:
    """Prix de marche de reference.

    On utilise la mediane des prix debarrasses des valeurs aberrantes : elle
    resiste mieux que la moyenne aux annonces fantaisistes.
    """
    cleaned = remove_outliers(prices)
    if not cleaned:
        return None
    return statistics.median(cleaned)


def price_by_city(listings: Iterable[Any]) -> dict[str, dict[str, float]]:
    """Prix moyen, median et volume par ville."""
    grouped: dict[str, list[float]] = {}
    for listing in listings:
        city = getattr(listing, "location", None) or "Inconnu"
        price = getattr(listing, "price", None)
        if price is None:
            continue
        grouped.setdefault(str(city), []).append(float(price))

    result: dict[str, dict[str, float]] = {}
    for city, prices in sorted(grouped.items()):
        if not prices:
            continue
        result[city] = {
            "count": len(prices),
            "average_price": round(statistics.fmean(prices), 2),
            "median_price": round(statistics.median(prices), 2),
            "min_price": round(min(prices), 2),
            "max_price": round(max(prices), 2),
        }
    return result


def price_over_time(listings: Iterable[Any]) -> list[dict[str, Any]]:
    """Evolution du prix moyen par jour de publication."""
    grouped: dict[str, list[float]] = {}
    for listing in listings:
        moment = getattr(listing, "published_at", None) or getattr(listing, "scraped_at", None)
        price = getattr(listing, "price", None)
        if moment is None or price is None:
            continue
        day = moment.date().isoformat()
        grouped.setdefault(day, []).append(float(price))

    return [
        {
            "date": day,
            "average_price": round(statistics.fmean(prices), 2),
            "median_price": round(statistics.median(prices), 2),
            "count": len(prices),
        }
        for day, prices in sorted(grouped.items())
    ]


def analyze_pricing(
    listings: Sequence[Any],
    currency: str = "MAD",
    bins: int = DEFAULT_BINS,
) -> PriceStats:
    """Calcule l'ensemble des indicateurs de prix d'une recherche."""
    prices = _prices_of(listings)
    if not prices:
        return PriceStats(total_listings=0, unique_sellers=0, currency=currency)

    sellers = {
        (getattr(listing, "seller_name", None) or "").strip().lower()
        for listing in listings
        if (getattr(listing, "seller_name", None) or "").strip()
    }
    buckets = build_distribution(prices, bins=bins)

    return PriceStats(
        total_listings=len(prices),
        unique_sellers=len(sellers),
        min_price=min(prices),
        max_price=max(prices),
        average_price=statistics.fmean(prices),
        median_price=statistics.median(prices),
        std_deviation=statistics.pstdev(prices) if len(prices) > 1 else 0.0,
        percentile_25=percentile(prices, 0.25),
        percentile_75=percentile(prices, 0.75),
        estimated_market_price=estimate_market_price(prices),
        most_common_range=most_common_range(buckets),
        currency=currency,
        distribution=buckets,
        price_by_city=price_by_city(listings),
        price_history=price_over_time(listings),
    )


#: Taille minimale d'un groupe pour disposer d'un prix de marche propre.
MIN_GROUP_SIZE = 5


def market_price_by_product(
    listings: Iterable[Any], min_group_size: int = MIN_GROUP_SIZE
) -> dict[str, float]:
    """Prix de marche calcule separement pour chaque produit canonique.

    Une recherche large comme "RTX 4060" ramene aussi bien des cartes
    graphiques (~3 300 DH) que des PC complets (~9 800 DH). Un prix de marche
    unique fausserait alors toutes les remises : on calcule donc une reference
    par groupe de produits des que celui-ci est assez fourni.
    """
    grouped: dict[str, list[float]] = {}
    for listing in listings:
        price = getattr(listing, "price", None)
        if price is None:
            continue
        signature = product_signature(getattr(listing, "title", ""))
        if not signature:
            continue
        grouped.setdefault(signature, []).append(float(price))

    prices: dict[str, float] = {}
    for signature, values in grouped.items():
        if len(values) < min_group_size:
            continue
        estimated = estimate_market_price(values)
        if estimated:
            prices[signature] = estimated
    return prices
