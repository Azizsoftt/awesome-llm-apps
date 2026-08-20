"""Orchestration complete d'une recherche de marche.

Enchainement applique, conforme au flux cible ::

    Collectors -> Base de donnees -> Nettoyage -> Deduplication
      -> Analyse statistique Python -> Meilleures affaires -> Gemini (cache)

L'IA n'intervient qu'a la toute fin, sur un resume compact, et son resultat
est mis en cache pour eviter tout appel redondant.
"""

from __future__ import annotations

import hashlib
import json
import math
from dataclasses import dataclass, field
from datetime import timedelta
from typing import Any, Sequence

from sqlalchemy import select
from sqlalchemy.orm import Session

from app.ai.gemini import get_gemini_client
from app.analysis.competition import analyze_competition
from app.analysis.pricing import analyze_pricing, market_price_by_product
from app.analysis.profitability import analyze_profitability, estimate_profit_for_listings
from app.analysis.scoring import ScoredListing, best_deals, global_opportunity_score, score_listings
from app.collectors.base import RawListing
from app.collectors.registry import get_enabled_collectors
from app.config import settings
from app.database.models import AIAnalysis, Listing, Location, MarketAnalysis, Search, utcnow
from app.logging_config import get_logger
from app.services.normalization import matches_query
from app.services.product_service import listing_to_dict, query_listings, store_listings

logger = get_logger(__name__)

#: Nombre d'annonces analysees au maximum pour une recherche.
MAX_LISTINGS_PER_SEARCH = 500
#: Rayon de la Terre en kilometres (formule de haversine).
EARTH_RADIUS_KM = 6371.0


@dataclass(slots=True)
class SearchParameters:
    """Criteres de recherche saisis par l'utilisateur."""

    query: str
    category: str | None = None
    location: str | None = None
    radius_km: int | None = None
    min_price: float | None = None
    max_price: float | None = None
    condition: str | None = None
    purchase_cost: float | None = None
    transport_cost: float | None = None
    repair_cost: float | None = None
    other_costs: float | None = None
    use_ai: bool = False

    @property
    def extra_costs(self) -> float:
        """Couts annexes hors prix d'achat."""
        return sum(
            value or 0.0
            for value in (self.transport_cost, self.repair_cost, self.other_costs)
        )

    def as_dict(self) -> dict[str, Any]:
        return {
            "query": self.query,
            "category": self.category,
            "location": self.location,
            "radius_km": self.radius_km,
            "min_price": self.min_price,
            "max_price": self.max_price,
            "condition": self.condition,
            "purchase_cost": self.purchase_cost,
            "transport_cost": self.transport_cost,
            "repair_cost": self.repair_cost,
            "other_costs": self.other_costs,
        }


@dataclass(slots=True)
class SearchResult:
    """Resultat complet d'une recherche, pret pour l'API et les gabarits."""

    search_id: int
    analysis_id: int
    parameters: dict[str, Any]
    stats: dict[str, Any]
    competition: dict[str, Any]
    profitability: dict[str, Any]
    listings: list[dict[str, Any]] = field(default_factory=list)
    best_deals: list[dict[str, Any]] = field(default_factory=list)
    opportunity_score: float = 0.0
    estimated_profit: float = 0.0
    currency: str = "MAD"
    collectors_used: list[str] = field(default_factory=list)
    ai: dict[str, Any] | None = None

    def as_dict(self) -> dict[str, Any]:
        return {
            "search_id": self.search_id,
            "analysis_id": self.analysis_id,
            "parameters": self.parameters,
            "stats": self.stats,
            "competition": self.competition,
            "profitability": self.profitability,
            "listings": self.listings,
            "best_deals": self.best_deals,
            "opportunity_score": self.opportunity_score,
            "estimated_profit": self.estimated_profit,
            "currency": self.currency,
            "collectors_used": self.collectors_used,
            "ai": self.ai,
        }


# ---------------------------------------------------------------------------
# Collecte et nettoyage
# ---------------------------------------------------------------------------


def haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    """Distance orthodromique entre deux points, en kilometres."""
    phi1, phi2 = math.radians(lat1), math.radians(lat2)
    delta_phi = math.radians(lat2 - lat1)
    delta_lambda = math.radians(lon2 - lon1)
    a = (
        math.sin(delta_phi / 2) ** 2
        + math.cos(phi1) * math.cos(phi2) * math.sin(delta_lambda / 2) ** 2
    )
    return 2 * EARTH_RADIUS_KM * math.asin(math.sqrt(a))


def _location_center(db: Session, location: str | None) -> tuple[float, float] | None:
    """Coordonnees du centre d'une ville de reference."""
    if not location:
        return None
    record = db.execute(
        select(Location).where(Location.name.ilike(location.strip()))
    ).scalar_one_or_none()
    if record is None or record.latitude is None or record.longitude is None:
        return None
    return record.latitude, record.longitude


def clean_raw_listings(raws: Sequence[RawListing], params: SearchParameters) -> list[RawListing]:
    """Nettoie les annonces brutes avant enregistrement.

    Sont ecartees : les annonces sans identifiant, sans titre, a prix nul ou
    manifestement invalide, ainsi que les doublons du meme lot.
    """
    cleaned: list[RawListing] = []
    seen: set[tuple[str, str]] = set()

    for raw in raws:
        if not raw.external_id or not str(raw.title).strip():
            continue
        try:
            price = float(raw.price)
        except (TypeError, ValueError):
            continue
        if price <= 0 or price > 10_000_000:
            continue

        key = (raw.source, str(raw.external_id))
        if key in seen:
            continue
        seen.add(key)

        raw.price = price
        raw.title = " ".join(str(raw.title).split())[:500]
        if raw.location:
            raw.location = raw.location.strip()
        cleaned.append(raw)

    return cleaned


def collect(params: SearchParameters) -> tuple[list[RawListing], list[str]]:
    """Interroge tous les collectors actifs ; une source en echec est ignoree."""
    collected: list[RawListing] = []
    used: list[str] = []

    for collector in get_enabled_collectors():
        try:
            results = collector.search(
                params.query,
                location=params.location,
                radius_km=params.radius_km,
                min_price=params.min_price,
                max_price=params.max_price,
                condition=params.condition,
            )
        except Exception as exc:  # une source defaillante ne bloque pas la recherche
            logger.error("Collector %s en echec : %s", collector.name, exc)
            continue
        used.append(collector.name)
        collected.extend(results)

    return collected, used


def _filter_by_radius(
    db: Session, listings: Sequence[Listing], params: SearchParameters
) -> list[Listing]:
    """Restreint les annonces au rayon demande autour de la ville choisie."""
    if not params.location or not params.radius_km:
        return list(listings)
    center = _location_center(db, params.location)
    if center is None:
        return list(listings)

    lat, lon = center
    kept: list[Listing] = []
    for listing in listings:
        if listing.latitude is None or listing.longitude is None:
            # Sans coordonnees, on se fie au nom de la ville.
            if (listing.location or "").strip().lower() == params.location.strip().lower():
                kept.append(listing)
            continue
        if haversine_km(lat, lon, listing.latitude, listing.longitude) <= params.radius_km:
            kept.append(listing)
    return kept


# ---------------------------------------------------------------------------
# Persistance de la recherche et de l'analyse
# ---------------------------------------------------------------------------


def _record_search(db: Session, params: SearchParameters) -> Search:
    search = Search(
        query=params.query,
        category=params.category,
        location=params.location,
        radius_km=params.radius_km,
        min_price=params.min_price,
        max_price=params.max_price,
    )
    db.add(search)
    db.flush()
    return search


def _record_analysis(
    db: Session,
    search: Search,
    stats: dict[str, Any],
    competition: dict[str, Any],
    opportunity: float,
    estimated_profit: float,
) -> MarketAnalysis:
    analysis = MarketAnalysis(
        search_id=search.id,
        total_listings=stats.get("total_listings", 0),
        unique_sellers=stats.get("unique_sellers", 0),
        min_price=stats.get("min_price"),
        max_price=stats.get("max_price"),
        average_price=stats.get("average_price"),
        median_price=stats.get("median_price"),
        estimated_market_price=stats.get("estimated_market_price"),
        competition_score=competition.get("score"),
        demand_score=competition.get("demand_score"),
        opportunity_score=opportunity,
        estimated_profit=estimated_profit,
        analysis_text=competition.get("summary"),
    )
    db.add(analysis)
    db.flush()
    return analysis


# ---------------------------------------------------------------------------
# Cache des analyses IA
# ---------------------------------------------------------------------------


def data_fingerprint(
    stats: dict[str, Any],
    best: list[dict[str, Any]],
    profitability: dict[str, Any] | None = None,
) -> str:
    """Empreinte des donnees analysees.

    Si l'empreinte n'a pas change, le cache reste valide et aucun appel n'est
    envoye a Gemini.
    """
    payload = {
        "total": stats.get("total_listings"),
        "median": stats.get("median_price"),
        "average": stats.get("average_price"),
        "min": stats.get("min_price"),
        "max": stats.get("max_price"),
        "best": [(item.get("id"), item.get("price")) for item in best[:5]],
        "cost": (profitability or {}).get("total_cost"),
    }
    raw = json.dumps(payload, sort_keys=True, default=str).encode("utf-8")
    return hashlib.sha256(raw).hexdigest()[:32]


def _cached_ai_analysis(
    db: Session, analysis_id: int, fingerprint: str
) -> AIAnalysis | None:
    """Retourne une analyse IA encore valide pour ces memes donnees."""
    ttl = timedelta(hours=max(0, settings.ai_cache_ttl_hours))
    limit = utcnow() - ttl
    records = db.execute(
        select(AIAnalysis)
        .where(AIAnalysis.analysis_id == analysis_id)
        .order_by(AIAnalysis.created_at.desc())
    ).scalars()

    for record in records:
        if record.created_at and record.created_at < limit:
            continue
        try:
            stored = json.loads(record.response or "{}")
        except json.JSONDecodeError:
            continue
        if stored.get("_fingerprint") == fingerprint:
            return record
    return None


def run_ai_analysis(
    db: Session,
    analysis: MarketAnalysis,
    params: SearchParameters,
    stats: dict[str, Any],
    competition: dict[str, Any],
    profitability: dict[str, Any],
    best: list[dict[str, Any]],
    force: bool = False,
) -> dict[str, Any]:
    """Retourne l'analyse IA, depuis le cache si les donnees sont inchangees."""
    fingerprint = data_fingerprint(stats, best, profitability)

    if not force:
        cached = _cached_ai_analysis(db, analysis.id, fingerprint)
        if cached is not None:
            payload = json.loads(cached.response or "{}")
            payload["cached"] = True
            logger.info("Analyse IA servie depuis le cache (analysis_id=%s).", analysis.id)
            return payload

    client = get_gemini_client()
    result, prompt = client.analyze(
        product=params.query,
        city=params.location,
        stats=stats,
        competition=competition,
        profitability=profitability,
        best_listings=best,
        currency=settings.default_currency,
    )
    result["_fingerprint"] = fingerprint
    result["cached"] = False

    # Le prompt stocke ne contient que des statistiques agregees, aucune donnee
    # sensible et surtout aucune cle API.
    db.add(
        AIAnalysis(
            analysis_id=analysis.id,
            model=client.model if result.get("ai_available") else "fallback",
            prompt=prompt,
            response=json.dumps(result, ensure_ascii=False),
        )
    )
    db.commit()
    return result


# ---------------------------------------------------------------------------
# Point d'entree principal
# ---------------------------------------------------------------------------


def run_search(db: Session, params: SearchParameters) -> SearchResult:
    """Execute la chaine complete et renvoie un resultat exploitable."""
    raws, collectors_used = collect(params)
    cleaned = clean_raw_listings(raws, params)
    if cleaned:
        store_listings(db, cleaned)

    # Les annonces analysees sont relues depuis la base : on beneficie ainsi
    # de la deduplication et de l'historique deja enregistres.
    candidates = query_listings(
        db,
        query=None,
        location=params.location,
        category=params.category,
        condition=params.condition,
        min_price=params.min_price,
        max_price=params.max_price,
        limit=MAX_LISTINGS_PER_SEARCH * 4,
    )
    listings = [listing for listing in candidates if matches_query(listing.title, params.query)]
    listings = _filter_by_radius(db, listings, params)[:MAX_LISTINGS_PER_SEARCH]

    stats = analyze_pricing(listings, currency=settings.default_currency)
    competition = analyze_competition(listings)
    market_price = stats.estimated_market_price or stats.median_price

    # Une recherche large peut melanger plusieurs produits (une carte
    # graphique et un PC complet, par exemple) : chaque annonce est donc
    # comparee au prix de marche de son propre produit quand il est connu.
    group_prices = market_price_by_product(listings)

    scored: list[ScoredListing] = score_listings(
        listings, market_price, extra_costs=params.extra_costs, group_prices=group_prices
    )
    deals = best_deals(
        listings,
        market_price,
        limit=20,
        min_score=60.0,
        extra_costs=params.extra_costs,
        group_prices=group_prices,
    )

    purchase_cost = params.purchase_cost
    if not purchase_cost and deals:
        # Sans saisie utilisateur, on prend la meilleure affaire comme
        # hypothese de prix d'achat.
        purchase_cost = float(deals[0].listing.price)

    profitability = analyze_profitability(
        market_price=market_price,
        purchase_cost=purchase_cost,
        transport_cost=params.transport_cost,
        repair_cost=params.repair_cost,
        other_costs=params.other_costs,
        currency=settings.default_currency,
    )
    estimated_profit = estimate_profit_for_listings(
        [item.listing for item in deals], market_price, extra_costs=params.extra_costs
    )
    opportunity = global_opportunity_score(scored)

    search = _record_search(db, params)
    analysis = _record_analysis(
        db,
        search,
        stats.as_dict(),
        competition.as_dict(),
        opportunity,
        estimated_profit,
    )
    db.commit()

    result = SearchResult(
        search_id=search.id,
        analysis_id=analysis.id,
        parameters=params.as_dict(),
        stats=stats.as_dict(),
        competition=competition.as_dict(),
        profitability=profitability.as_dict(),
        listings=[item.as_dict() for item in scored] or [
            listing_to_dict(listing) for listing in listings
        ],
        best_deals=[item.as_dict() for item in deals],
        opportunity_score=opportunity,
        estimated_profit=estimated_profit,
        currency=settings.default_currency,
        collectors_used=collectors_used,
    )

    if params.use_ai:
        result.ai = run_ai_analysis(
            db,
            analysis,
            params,
            result.stats,
            result.competition,
            result.profitability,
            result.best_deals,
        )

    logger.info(
        "Recherche %r (%s) : %d annonces analysees, concurrence %s, opportunite %.1f",
        params.query,
        params.location or "toutes villes",
        stats.total_listings,
        competition.level,
        opportunity,
    )
    return result


def get_analysis_result(db: Session, analysis_id: int) -> dict[str, Any] | None:
    """Recharge une analyse enregistree et ses annonces associees."""
    analysis = db.get(MarketAnalysis, analysis_id)
    if analysis is None:
        return None
    search = db.get(Search, analysis.search_id)
    if search is None:
        return None

    params = SearchParameters(
        query=search.query,
        category=search.category,
        location=search.location,
        radius_km=search.radius_km,
        min_price=search.min_price,
        max_price=search.max_price,
    )
    candidates = query_listings(
        db,
        location=params.location,
        category=params.category,
        min_price=params.min_price,
        max_price=params.max_price,
        limit=MAX_LISTINGS_PER_SEARCH * 4,
    )
    listings = [listing for listing in candidates if matches_query(listing.title, params.query)]
    listings = _filter_by_radius(db, listings, params)[:MAX_LISTINGS_PER_SEARCH]

    stats = analyze_pricing(listings, currency=settings.default_currency)
    competition = analyze_competition(listings)
    market_price = stats.estimated_market_price or stats.median_price
    group_prices = market_price_by_product(listings)
    scored = score_listings(listings, market_price, group_prices=group_prices)
    deals = best_deals(listings, market_price, limit=20, group_prices=group_prices)
    profitability = analyze_profitability(
        market_price=market_price,
        purchase_cost=float(deals[0].listing.price) if deals else None,
        currency=settings.default_currency,
    )

    return SearchResult(
        search_id=search.id,
        analysis_id=analysis.id,
        parameters=params.as_dict(),
        stats=stats.as_dict(),
        competition=competition.as_dict(),
        profitability=profitability.as_dict(),
        listings=[item.as_dict() for item in scored],
        best_deals=[item.as_dict() for item in deals],
        opportunity_score=global_opportunity_score(scored),
        estimated_profit=analysis.estimated_profit or 0.0,
        currency=settings.default_currency,
        collectors_used=[],
    ).as_dict()
