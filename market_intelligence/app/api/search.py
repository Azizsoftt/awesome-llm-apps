"""Routes de recherche : formulaire, execution et meilleures affaires."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.api.schemas import SearchRequest, SearchResponse
from app.collectors.registry import available_collectors
from app.config import settings
from app.database.connection import get_db
from app.logging_config import get_logger
from app.services.product_service import list_categories, list_locations
from app.services.search_service import SearchParameters, run_search

logger = get_logger(__name__)

router = APIRouter(tags=["search"])

#: Rayons proposes dans le formulaire (en kilometres).
RADIUS_CHOICES = [5, 10, 25, 50, 100, 200]

#: Etats proposes dans le formulaire, avec leur libelle francais.
CONDITION_CHOICES = [
    ("all", "Tous"),
    ("new", "Neuf"),
    ("like_new", "Comme neuf"),
    ("used", "Occasion"),
    ("refurbished", "Reconditionne"),
]


def _templates(request: Request):
    """Recupere le moteur Jinja2 attache a l'application."""
    return request.app.state.templates


def form_context(db: Session, request: Request) -> dict[str, Any]:
    """Donnees communes aux formulaires de recherche."""
    return {
        "request": request,
        "cities": [location.name for location in list_locations(db)],
        "categories": [category.name for category in list_categories(db)],
        "radius_choices": RADIUS_CHOICES,
        "condition_choices": CONDITION_CHOICES,
        "default_city": settings.default_city,
        "default_radius": settings.default_radius_km,
        "currency": settings.default_currency,
        "ai_enabled": settings.ai_enabled,
        "collectors": available_collectors(),
    }


def _to_parameters(payload: SearchRequest) -> SearchParameters:
    """Convertit la requete validee en parametres metier."""
    return SearchParameters(
        query=payload.query,
        category=payload.category,
        location=payload.location,
        radius_km=payload.radius_km,
        min_price=payload.min_price,
        max_price=payload.max_price,
        condition=payload.condition,
        purchase_cost=payload.purchase_cost,
        transport_cost=payload.transport_cost,
        repair_cost=payload.repair_cost,
        other_costs=payload.other_costs,
        use_ai=payload.use_ai and settings.ai_enabled,
    )


@router.get("/search", response_class=HTMLResponse, include_in_schema=False)
def search_page(
    request: Request,
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    category: str | None = Query(default=None, max_length=80),
    location: str | None = Query(default=None, max_length=80),
    radius_km: int | None = Query(default=None, ge=0, le=500),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    condition: str | None = Query(default="all", max_length=20),
    purchase_cost: float | None = Query(default=None, ge=0),
    transport_cost: float | None = Query(default=None, ge=0),
    repair_cost: float | None = Query(default=None, ge=0),
    other_costs: float | None = Query(default=None, ge=0),
) -> HTMLResponse:
    """Page de resultats (HTML). Sans requete, affiche le formulaire."""
    context = form_context(db, request)

    if not query or not query.strip():
        context["error"] = None
        return _templates(request).TemplateResponse(request, "index.html", context)

    try:
        payload = SearchRequest(
            query=query,
            category=category,
            location=location,
            radius_km=radius_km if radius_km is not None else settings.default_radius_km,
            min_price=min_price,
            max_price=max_price,
            condition=condition,
            purchase_cost=purchase_cost,
            transport_cost=transport_cost,
            repair_cost=repair_cost,
            other_costs=other_costs,
        )
    except ValueError as exc:
        context["error"] = str(exc)
        return _templates(request).TemplateResponse(request, "index.html", context, status_code=400)

    result = run_search(db, _to_parameters(payload))
    context.update({"result": result.as_dict(), "form": payload.model_dump()})
    return _templates(request).TemplateResponse(request, "results.html", context)


@router.post("/api/search", response_model=SearchResponse, tags=["api"])
def api_search(payload: SearchRequest, db: Session = Depends(get_db)) -> SearchResponse:
    """Lance une recherche complete et renvoie l'analyse au format JSON."""
    result = run_search(db, _to_parameters(payload))
    return SearchResponse(**result.as_dict())


@router.get("/api/search", response_model=SearchResponse, tags=["api"])
def api_search_get(
    db: Session = Depends(get_db),
    query: str = Query(..., min_length=1, max_length=120),
    category: str | None = Query(default=None, max_length=80),
    location: str | None = Query(default=None, max_length=80),
    radius_km: int | None = Query(default=None, ge=0, le=500),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    condition: str | None = Query(default="all", max_length=20),
    use_ai: bool = Query(default=False),
) -> SearchResponse:
    """Variante GET de la recherche, pratique pour les tests rapides."""
    try:
        payload = SearchRequest(
            query=query,
            category=category,
            location=location,
            radius_km=radius_km if radius_km is not None else settings.default_radius_km,
            min_price=min_price,
            max_price=max_price,
            condition=condition,
            use_ai=use_ai,
        )
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc

    result = run_search(db, _to_parameters(payload))
    return SearchResponse(**result.as_dict())


@router.get("/best-deals", response_class=HTMLResponse, include_in_schema=False)
def best_deals_page(
    request: Request,
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    location: str | None = Query(default=None, max_length=80),
) -> HTMLResponse:
    """Page des meilleures opportunites, triees par score decroissant."""
    context = form_context(db, request)
    effective_query = (query or "").strip()

    if not effective_query:
        context.update({"deals": [], "form": {"query": "", "location": location}})
        return _templates(request).TemplateResponse(request, "best_deals.html", context)

    payload = SearchRequest(query=effective_query, location=location)
    result = run_search(db, _to_parameters(payload)).as_dict()
    context.update(
        {
            "deals": result["best_deals"],
            "result": result,
            "form": payload.model_dump(),
        }
    )
    return _templates(request).TemplateResponse(request, "best_deals.html", context)


@router.get("/api/best-deals", tags=["api"])
def api_best_deals(
    db: Session = Depends(get_db),
    query: str = Query(..., min_length=1, max_length=120),
    location: str | None = Query(default=None, max_length=80),
    limit: int = Query(default=10, ge=1, le=100),
) -> dict[str, Any]:
    """Meilleures affaires au format JSON."""
    payload = SearchRequest(query=query, location=location)
    result = run_search(db, _to_parameters(payload)).as_dict()
    return {
        "query": query,
        "location": location,
        "market_price": result["stats"].get("estimated_market_price"),
        "currency": result["currency"],
        "count": len(result["best_deals"][:limit]),
        "deals": result["best_deals"][:limit],
    }


@router.get("/map", response_class=HTMLResponse, include_in_schema=False)
def map_page(
    request: Request,
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    location: str | None = Query(default=None, max_length=80),
) -> HTMLResponse:
    """Carte des annonces (Leaflet + OpenStreetMap)."""
    context = form_context(db, request)
    effective_query = (query or "").strip()

    if not effective_query:
        context.update({"markers": [], "form": {"query": "", "location": location}})
        return _templates(request).TemplateResponse(request, "map.html", context)

    payload = SearchRequest(query=effective_query, location=location)
    result = run_search(db, _to_parameters(payload)).as_dict()
    markers = [
        item
        for item in result["listings"]
        if item.get("latitude") is not None and item.get("longitude") is not None
    ]
    context.update({"markers": markers, "result": result, "form": payload.model_dump()})
    return _templates(request).TemplateResponse(request, "map.html", context)


@router.get("/api/map", tags=["api"])
def api_map(
    db: Session = Depends(get_db),
    query: str = Query(..., min_length=1, max_length=120),
    location: str | None = Query(default=None, max_length=80),
) -> dict[str, Any]:
    """Points geolocalises correspondant a une recherche."""
    payload = SearchRequest(query=query, location=location)
    result = run_search(db, _to_parameters(payload)).as_dict()
    markers = [
        {
            "id": item.get("id"),
            "title": item.get("title"),
            "price": item.get("price"),
            "currency": item.get("currency"),
            "location": item.get("location"),
            "seller_name": item.get("seller_name"),
            "latitude": item.get("latitude"),
            "longitude": item.get("longitude"),
            "listing_url": item.get("listing_url"),
            "opportunity_score": item.get("opportunity_score", 0),
            "grade": item.get("grade"),
        }
        for item in result["listings"]
        if item.get("latitude") is not None and item.get("longitude") is not None
    ]
    return {"query": query, "count": len(markers), "markers": markers}
