"""Routes d'analyse : tableau de bord, rentabilite et analyse IA."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Request
from fastapi.responses import HTMLResponse
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.analysis.profitability import analyze_profitability
from app.api.schemas import AIAnalysisRequest, ProfitabilityRequest
from app.config import settings
from app.database.connection import get_db
from app.database.models import MarketAnalysis, Search
from app.logging_config import get_logger
from app.services.product_service import list_categories, list_locations
from app.services.search_service import (
    SearchParameters,
    get_analysis_result,
    run_ai_analysis,
)

logger = get_logger(__name__)

router = APIRouter(tags=["analysis"])


def _templates(request: Request):
    return request.app.state.templates


@router.get("/analysis/{analysis_id}", response_class=HTMLResponse, include_in_schema=False)
def analysis_page(
    analysis_id: int, request: Request, db: Session = Depends(get_db)
) -> HTMLResponse:
    """Tableau de bord detaille d'une analyse enregistree."""
    result = get_analysis_result(db, analysis_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")

    context = {
        "request": request,
        "cities": [location.name for location in list_locations(db)],
        "categories": [category.name for category in list_categories(db)],
        "currency": settings.default_currency,
        "ai_enabled": settings.ai_enabled,
        "result": result,
        "analysis_id": analysis_id,
    }
    return _templates(request).TemplateResponse(request, "analysis.html", context)


@router.get("/api/analysis/{analysis_id}", tags=["api"])
def api_analysis(analysis_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Analyse complete au format JSON."""
    result = get_analysis_result(db, analysis_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")
    return result


@router.post("/api/analysis/ai", tags=["api"])
def api_ai_analysis(
    payload: AIAnalysisRequest, db: Session = Depends(get_db)
) -> dict[str, Any]:
    """Lance (ou recupere depuis le cache) l'analyse qualitative de l'IA.

    Si `GOOGLE_API_KEY` n'est pas configuree, l'endpoint reste fonctionnel et
    renvoie l'analyse de repli avec `ai_available = false`.
    """
    analysis = db.get(MarketAnalysis, payload.analysis_id)
    if analysis is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")

    result = get_analysis_result(db, payload.analysis_id)
    if result is None:
        raise HTTPException(status_code=404, detail="Analyse introuvable.")

    profitability = result["profitability"]
    if payload.has_costs:
        # Les couts saisis par l'utilisateur priment sur l'hypothese par defaut,
        # afin que l'analyse IA commente exactement les chiffres affiches.
        profitability = analyze_profitability(
            market_price=result["stats"].get("estimated_market_price"),
            purchase_cost=payload.purchase_cost,
            transport_cost=payload.transport_cost,
            repair_cost=payload.repair_cost,
            other_costs=payload.other_costs,
            currency=settings.default_currency,
        ).as_dict()
        result["profitability"] = profitability

    search = db.get(Search, analysis.search_id)
    params = SearchParameters(
        query=search.query if search else "",
        category=search.category if search else None,
        location=search.location if search else None,
        radius_km=search.radius_km if search else None,
        min_price=search.min_price if search else None,
        max_price=search.max_price if search else None,
    )

    ai_result = run_ai_analysis(
        db,
        analysis,
        params,
        result["stats"],
        result["competition"],
        profitability,
        result["best_deals"],
        force=payload.force_refresh,
    )
    ai_result.pop("_fingerprint", None)
    return {
        "analysis_id": payload.analysis_id,
        "ai_enabled": settings.ai_enabled,
        "message": None if settings.ai_enabled else "AI Analysis unavailable",
        "analysis": ai_result,
    }


@router.post("/api/profitability", tags=["api"])
def api_profitability(payload: ProfitabilityRequest) -> dict[str, Any]:
    """Simulateur de rentabilite : cout total, benefice, marge et ROI."""
    result = analyze_profitability(
        market_price=payload.market_price,
        purchase_cost=payload.purchase_cost,
        transport_cost=payload.transport_cost,
        repair_cost=payload.repair_cost,
        other_costs=payload.other_costs,
        selling_price=payload.selling_price,
        currency=settings.default_currency,
    )
    return result.as_dict()


@router.get("/api/searches", tags=["api"])
def api_searches(db: Session = Depends(get_db), limit: int = 20) -> dict[str, Any]:
    """Historique des dernieres recherches et de leurs analyses."""
    limit = max(1, min(limit, 100))
    searches = list(
        db.execute(select(Search).order_by(Search.created_at.desc()).limit(limit)).scalars()
    )
    history: list[dict[str, Any]] = []
    for search in searches:
        analysis = db.execute(
            select(MarketAnalysis)
            .where(MarketAnalysis.search_id == search.id)
            .order_by(MarketAnalysis.created_at.desc())
            .limit(1)
        ).scalar_one_or_none()
        history.append(
            {
                "search_id": search.id,
                "query": search.query,
                "location": search.location,
                "category": search.category,
                "created_at": search.created_at.isoformat() if search.created_at else None,
                "analysis_id": analysis.id if analysis else None,
                "total_listings": analysis.total_listings if analysis else 0,
                "median_price": analysis.median_price if analysis else None,
                "opportunity_score": analysis.opportunity_score if analysis else None,
            }
        )
    return {"count": len(history), "searches": history}
