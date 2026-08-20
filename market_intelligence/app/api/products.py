"""Routes produits et annonces."""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Depends, HTTPException, Query, Request
from fastapi.responses import HTMLResponse
from sqlalchemy.orm import Session

from app.analysis.pricing import analyze_pricing
from app.config import settings
from app.database.connection import get_db
from app.services.product_service import (
    get_listing,
    get_price_history,
    get_product,
    list_categories,
    list_locations,
    listing_to_dict,
    product_to_dict,
    query_listings,
    search_products,
)

router = APIRouter(tags=["products"])


def _templates(request: Request):
    return request.app.state.templates


def _base_context(db: Session, request: Request) -> dict[str, Any]:
    return {
        "request": request,
        "cities": [location.name for location in list_locations(db)],
        "categories": [category.name for category in list_categories(db)],
        "currency": settings.default_currency,
        "ai_enabled": settings.ai_enabled,
    }


@router.get("/listings", response_class=HTMLResponse, include_in_schema=False)
def listings_page(
    request: Request,
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    location: str | None = Query(default=None, max_length=80),
    category: str | None = Query(default=None, max_length=80),
    condition: str | None = Query(default=None, max_length=20),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    page: int = Query(default=1, ge=1, le=1000),
) -> HTMLResponse:
    """Liste paginee des annonces deja collectees."""
    page_size = 50
    listings = query_listings(
        db,
        query=query,
        location=location,
        category=category,
        condition=condition,
        min_price=min_price,
        max_price=max_price,
        limit=page_size,
        offset=(page - 1) * page_size,
    )
    stats = analyze_pricing(listings, currency=settings.default_currency)

    context = _base_context(db, request)
    context.update(
        {
            "listings": [listing_to_dict(listing) for listing in listings],
            "stats": stats.as_dict(),
            "page": page,
            "page_size": page_size,
            "form": {
                "query": query or "",
                "location": location or "",
                "category": category or "",
                "condition": condition or "all",
                "min_price": min_price,
                "max_price": max_price,
            },
        }
    )
    return _templates(request).TemplateResponse(request, "listings.html", context)


@router.get("/api/listings", tags=["api"])
def api_listings(
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    location: str | None = Query(default=None, max_length=80),
    category: str | None = Query(default=None, max_length=80),
    condition: str | None = Query(default=None, max_length=20),
    source: str | None = Query(default=None, max_length=50),
    min_price: float | None = Query(default=None, ge=0),
    max_price: float | None = Query(default=None, ge=0),
    limit: int = Query(default=50, ge=1, le=500),
    offset: int = Query(default=0, ge=0),
) -> dict[str, Any]:
    """Annonces filtrees, au format JSON."""
    listings = query_listings(
        db,
        query=query,
        location=location,
        category=category,
        condition=condition,
        source=source,
        min_price=min_price,
        max_price=max_price,
        limit=limit,
        offset=offset,
    )
    return {
        "count": len(listings),
        "limit": limit,
        "offset": offset,
        "listings": [listing_to_dict(listing) for listing in listings],
    }


@router.get("/listing/{listing_id}", response_class=HTMLResponse, include_in_schema=False)
def listing_page(
    listing_id: int, request: Request, db: Session = Depends(get_db)
) -> HTMLResponse:
    """Fiche detaillee d'une annonce."""
    listing = get_listing(db, listing_id)
    if listing is None:
        raise HTTPException(status_code=404, detail="Annonce introuvable.")

    product = get_product(db, listing.product_id) if listing.product_id else None
    siblings = (
        query_listings(db, product_id=listing.product_id, limit=200)
        if listing.product_id
        else [listing]
    )
    stats = analyze_pricing(siblings, currency=settings.default_currency)
    history = get_price_history(db, listing.id)

    context = _base_context(db, request)
    context.update(
        {
            "listing": listing_to_dict(listing),
            "product": product_to_dict(product) if product else None,
            "stats": stats.as_dict(),
            "history": [
                {"price": round(float(item.price), 2), "recorded_at": item.recorded_at.isoformat()}
                for item in history
            ],
            "similar": [listing_to_dict(item) for item in siblings if item.id != listing.id][:12],
        }
    )
    return _templates(request).TemplateResponse(request, "product.html", context)


@router.get("/api/listing/{listing_id}", tags=["api"])
def api_listing(listing_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detail d'une annonce, avec son historique de prix."""
    listing = get_listing(db, listing_id)
    if listing is None:
        raise HTTPException(status_code=404, detail="Annonce introuvable.")
    history = get_price_history(db, listing.id)
    return {
        **listing_to_dict(listing),
        "price_history": [
            {"price": round(float(item.price), 2), "recorded_at": item.recorded_at.isoformat()}
            for item in history
        ],
    }


@router.get("/product/{product_id}", response_class=HTMLResponse, include_in_schema=False)
def product_page(
    product_id: int, request: Request, db: Session = Depends(get_db)
) -> HTMLResponse:
    """Fiche produit : toutes les annonces rattachees et leurs statistiques."""
    product = get_product(db, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Produit introuvable.")

    listings = query_listings(db, product_id=product_id, limit=300)
    stats = analyze_pricing(listings, currency=settings.default_currency)

    context = _base_context(db, request)
    context.update(
        {
            "product": product_to_dict(product, listings),
            "listing": None,
            "stats": stats.as_dict(),
            "history": [],
            "similar": [listing_to_dict(item) for item in listings][:24],
        }
    )
    return _templates(request).TemplateResponse(request, "product.html", context)


@router.get("/api/product/{product_id}", tags=["api"])
def api_product(product_id: int, db: Session = Depends(get_db)) -> dict[str, Any]:
    """Detail d'un produit et statistiques associees."""
    product = get_product(db, product_id)
    if product is None:
        raise HTTPException(status_code=404, detail="Produit introuvable.")
    listings = query_listings(db, product_id=product_id, limit=300)
    stats = analyze_pricing(listings, currency=settings.default_currency)
    return {**product_to_dict(product, listings), "stats": stats.as_dict()}


@router.get("/api/products", tags=["api"])
def api_products(
    db: Session = Depends(get_db),
    query: str | None = Query(default=None, max_length=120),
    limit: int = Query(default=50, ge=1, le=200),
) -> dict[str, Any]:
    """Recherche de produits canoniques."""
    products = search_products(db, query=query, limit=limit)
    return {
        "count": len(products),
        "products": [product_to_dict(product) for product in products],
    }
