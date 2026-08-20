"""Detection des meilleures affaires et calcul de l'Opportunity Score.

Le principe : comparer chaque annonce au prix de marche estime, puis moduler
la remise obtenue par l'etat du bien, le type de vendeur et la fraicheur de
l'annonce.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timezone
from typing import Any, Sequence

from app.analysis.profitability import expected_selling_price
from app.services.normalization import product_signature

#: Grille de lecture demandee au cahier des charges.
GRADES: tuple[tuple[int, str, str], ...] = (
    (90, "Excellent", "success"),
    (75, "Very Good", "primary"),
    (60, "Good", "info"),
    (40, "Weak", "warning"),
    (0, "Poor", "danger"),
)

#: Bonus applique selon l'etat declare du bien.
CONDITION_BONUS = {
    "new": 8.0,
    "like_new": 5.0,
    "refurbished": 0.0,
    "used": -2.0,
}

#: Bonus applique selon le type de vendeur.
SELLER_BONUS = {
    "professional": 2.0,
    "individual": 0.0,
}


@dataclass(slots=True)
class ScoredListing:
    """Annonce enrichie de son score d'opportunite."""

    listing: Any
    market_price: float
    discount_percentage: float
    opportunity_score: float
    grade: str
    grade_color: str
    estimated_profit: float
    reasons: list[str] = field(default_factory=list)

    def as_dict(self) -> dict[str, Any]:
        listing = self.listing
        published = getattr(listing, "published_at", None)
        scraped = getattr(listing, "scraped_at", None)
        return {
            "id": getattr(listing, "id", None),
            "title": getattr(listing, "title", ""),
            "price": round(float(getattr(listing, "price", 0.0)), 2),
            "currency": getattr(listing, "currency", "MAD"),
            "condition": getattr(listing, "condition", None),
            "seller_name": getattr(listing, "seller_name", None),
            "seller_type": getattr(listing, "seller_type", None),
            "location": getattr(listing, "location", None),
            "latitude": getattr(listing, "latitude", None),
            "longitude": getattr(listing, "longitude", None),
            "listing_url": getattr(listing, "listing_url", None),
            "image_url": getattr(listing, "image_url", None),
            "source": getattr(listing, "source", None),
            "published_at": published.isoformat() if published else None,
            "scraped_at": scraped.isoformat() if scraped else None,
            "market_price": round(self.market_price, 2),
            "discount_percentage": round(self.discount_percentage, 2),
            "opportunity_score": round(self.opportunity_score, 1),
            "grade": self.grade,
            "grade_color": self.grade_color,
            "estimated_profit": round(self.estimated_profit, 2),
            "reasons": self.reasons,
        }


def _clamp(value: float, low: float = 0.0, high: float = 100.0) -> float:
    return max(low, min(high, value))


def discount_percentage(market_price: float, listing_price: float) -> float:
    """Remise par rapport au prix de marche, en pourcentage.

    Exemple : marche 3500 DH, annonce 2700 DH -> 22.86 %.
    """
    if market_price <= 0:
        return 0.0
    return (market_price - listing_price) / market_price * 100


def grade_for(score: float) -> tuple[str, str]:
    """Traduit un score en mention lisible et en couleur d'affichage."""
    for threshold, label, color in GRADES:
        if score >= threshold:
            return label, color
    return "Poor", "danger"


def _freshness_bonus(listing: Any, reference: datetime | None = None) -> float:
    """Une annonce recente a plus de chances d'etre encore disponible."""
    moment = getattr(listing, "published_at", None) or getattr(listing, "scraped_at", None)
    if moment is None:
        return 0.0
    now = reference or datetime.now(timezone.utc).replace(tzinfo=None)
    if moment.tzinfo is not None:
        moment = moment.astimezone(timezone.utc).replace(tzinfo=None)
    age_days = max(0, (now - moment).days)
    if age_days <= 3:
        return 5.0
    if age_days <= 7:
        return 3.0
    if age_days <= 21:
        return 0.0
    return -3.0


def opportunity_score(
    market_price: float,
    listing: Any,
    reference: datetime | None = None,
) -> tuple[float, float, list[str]]:
    """Calcule le score d'opportunite d'une annonce.

    Retourne le score (0-100), la remise en pourcentage et les motifs retenus.
    """
    price = float(getattr(listing, "price", 0.0) or 0.0)
    if market_price <= 0 or price <= 0:
        return 0.0, 0.0, ["Prix de marche indisponible."]

    discount = discount_percentage(market_price, price)
    reasons: list[str] = []

    # Une remise de 30 % ou plus sature la composante prix a 100 points.
    base = _clamp(discount / 30 * 100)
    if discount >= 20:
        reasons.append(f"Prix inferieur de {discount:.1f} % au prix de marche.")
    elif discount > 0:
        reasons.append(f"Leger avantage de prix ({discount:.1f} %).")
    else:
        reasons.append(f"Prix superieur au marche de {abs(discount):.1f} %.")

    condition = (getattr(listing, "condition", None) or "").lower()
    condition_bonus = CONDITION_BONUS.get(condition, 0.0)
    if condition_bonus > 0:
        reasons.append(f"Etat annonce avantageux ({condition.replace('_', ' ')}).")
    elif condition_bonus < 0:
        reasons.append("Materiel d'occasion : prevoir une verification.")

    seller_type = (getattr(listing, "seller_type", None) or "").lower()
    seller_bonus = SELLER_BONUS.get(seller_type, 0.0)
    if seller_bonus > 0:
        reasons.append("Vendeur professionnel : transaction generalement plus sure.")

    freshness = _freshness_bonus(listing, reference)
    if freshness > 0:
        reasons.append("Annonce recente.")
    elif freshness < 0:
        reasons.append("Annonce ancienne : disponibilite a confirmer.")

    score = _clamp(base + condition_bonus + seller_bonus + freshness)
    return score, discount, reasons


def reference_price_for(
    listing: Any,
    market_price: float,
    group_prices: dict[str, float] | None = None,
) -> float:
    """Prix de reference applicable a une annonce.

    On privilegie le prix de marche du produit exact ; a defaut, celui de
    l'ensemble de la recherche.
    """
    if not group_prices:
        return market_price
    signature = product_signature(getattr(listing, "title", ""))
    return group_prices.get(signature, market_price)


def score_listings(
    listings: Sequence[Any],
    market_price: float | None,
    extra_costs: float = 0.0,
    reference: datetime | None = None,
    group_prices: dict[str, float] | None = None,
) -> list[ScoredListing]:
    """Score toutes les annonces et les trie par opportunite decroissante.

    Chaque annonce est comparee au prix de marche de son propre produit
    lorsque celui-ci est connu (`group_prices`), sinon au prix de marche
    global de la recherche.
    """
    if not listings or not market_price or market_price <= 0:
        return []

    scored: list[ScoredListing] = []
    for listing in listings:
        price = getattr(listing, "price", None)
        if price is None:
            continue
        applicable = reference_price_for(listing, market_price, group_prices)
        sale_price = expected_selling_price(applicable)
        score, discount, reasons = opportunity_score(applicable, listing, reference)
        grade, color = grade_for(score)
        scored.append(
            ScoredListing(
                listing=listing,
                market_price=applicable,
                discount_percentage=discount,
                opportunity_score=score,
                grade=grade,
                grade_color=color,
                estimated_profit=round(sale_price - float(price) - extra_costs, 2),
                reasons=reasons,
            )
        )

    scored.sort(key=lambda item: item.opportunity_score, reverse=True)
    return scored


def best_deals(
    listings: Sequence[Any],
    market_price: float | None,
    limit: int = 10,
    min_score: float = 60.0,
    extra_costs: float = 0.0,
    group_prices: dict[str, float] | None = None,
) -> list[ScoredListing]:
    """Selectionne les meilleures affaires au-dessus d'un score plancher.

    Si aucune annonce n'atteint le seuil, les mieux classees sont tout de meme
    renvoyees afin que l'interface ne reste jamais vide.
    """
    scored = score_listings(
        listings, market_price, extra_costs=extra_costs, group_prices=group_prices
    )
    if not scored:
        return []
    selected = [item for item in scored if item.opportunity_score >= min_score]
    return (selected or scored)[:limit]


def global_opportunity_score(scored: Sequence[ScoredListing]) -> float:
    """Score d'opportunite global d'un marche.

    On retient la moyenne des cinq meilleures annonces : un marche est
    interessant s'il offre quelques bonnes affaires, pas si toutes les
    annonces sont moyennes.
    """
    if not scored:
        return 0.0
    top = [item.opportunity_score for item in scored[:5]]
    return round(sum(top) / len(top), 2)
