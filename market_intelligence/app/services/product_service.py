"""Persistance des produits et des annonces.

Ce module concentre toutes les ecritures en base : creation des produits
canoniques, insertion des annonces sans doublon (`source` + `external_id`) et
suivi de l'historique des prix.
"""

from __future__ import annotations

from typing import Any, Iterable, Sequence

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.collectors.base import RawListing
from app.database.models import (
    Category,
    Listing,
    Location,
    PriceHistory,
    Product,
    utcnow,
)
from app.logging_config import get_logger
from app.services.normalization import guess_category, normalize_product

logger = get_logger(__name__)

#: Villes marocaines proposees par defaut dans l'interface.
DEFAULT_LOCATIONS: list[dict[str, Any]] = [
    {"name": "Casablanca", "region": "Casablanca-Settat", "latitude": 33.5731, "longitude": -7.5898},
    {"name": "Rabat", "region": "Rabat-Sale-Kenitra", "latitude": 34.0209, "longitude": -6.8416},
    {"name": "Marrakech", "region": "Marrakech-Safi", "latitude": 31.6295, "longitude": -7.9811},
    {"name": "Tanger", "region": "Tanger-Tetouan-Al Hoceima", "latitude": 35.7595, "longitude": -5.8340},
    {"name": "Fes", "region": "Fes-Meknes", "latitude": 34.0331, "longitude": -5.0003},
    {"name": "Agadir", "region": "Souss-Massa", "latitude": 30.4278, "longitude": -9.5981},
]

#: Categories de base de l'arborescence produit.
DEFAULT_CATEGORIES: list[str] = [
    "Telephonie",
    "Informatique",
    "Jeux video",
    "Electromenager",
    "Image et son",
    "Autre",
]


def ensure_reference_data(db: Session) -> None:
    """Cree les villes et categories de reference au premier demarrage."""
    existing_locations = {
        name for (name,) in db.execute(select(Location.name)).all()
    }
    for entry in DEFAULT_LOCATIONS:
        if entry["name"] in existing_locations:
            continue
        db.add(
            Location(
                name=entry["name"],
                city=entry["name"],
                region=entry["region"],
                country="Morocco",
                latitude=entry["latitude"],
                longitude=entry["longitude"],
                radius_km=10,
            )
        )

    existing_categories = {name for (name,) in db.execute(select(Category.name)).all()}
    for name in DEFAULT_CATEGORIES:
        if name not in existing_categories:
            db.add(Category(name=name))

    db.commit()


def list_locations(db: Session) -> list[Location]:
    """Villes disponibles, triees par ordre alphabetique."""
    return list(db.execute(select(Location).order_by(Location.name)).scalars())


def list_categories(db: Session) -> list[Category]:
    """Categories disponibles."""
    return list(db.execute(select(Category).order_by(Category.name)).scalars())


def get_or_create_product(
    db: Session,
    title: str,
    category: str | None = None,
    extra: dict[str, Any] | None = None,
) -> Product:
    """Retourne le produit canonique correspondant au titre, en le creant si besoin."""
    normalized = normalize_product(title, category)
    if not normalized.normalized_name:
        normalized.normalized_name = normalized.name.lower()

    product = db.execute(
        select(Product).where(Product.normalized_name == normalized.normalized_name)
    ).scalar_one_or_none()

    if product is not None:
        # Complete les champs manquants avec les informations du collector.
        updated = False
        if extra:
            for field in ("brand", "model", "category", "subcategory"):
                value = extra.get(field)
                if value and not getattr(product, field):
                    setattr(product, field, value)
                    updated = True
        if updated:
            product.updated_at = utcnow()
        return product

    product = Product(
        name=normalized.name,
        normalized_name=normalized.normalized_name,
        brand=(extra or {}).get("brand") or normalized.brand,
        model=(extra or {}).get("model") or normalized.model,
        category=(extra or {}).get("category") or normalized.category or guess_category(title),
        subcategory=(extra or {}).get("subcategory"),
        description=None,
    )
    db.add(product)
    db.flush()  # attribue l'identifiant sans valider la transaction
    return product


def upsert_listing(db: Session, raw: RawListing) -> tuple[Listing, bool]:
    """Insere une annonce ou met a jour l'existante.

    Le couple (`source`, `external_id`) garantit qu'une meme annonce n'est
    jamais stockee deux fois. Tout changement de prix alimente
    `price_history`.

    Retourne l'annonce et un booleen indiquant s'il s'agit d'une creation.
    """
    existing = db.execute(
        select(Listing).where(
            Listing.source == raw.source, Listing.external_id == raw.external_id
        )
    ).scalar_one_or_none()

    product = get_or_create_product(db, raw.title, extra=raw.extra)

    if existing is not None:
        if existing.price != raw.price:
            db.add(PriceHistory(listing_id=existing.id, price=raw.price))
            existing.price = raw.price
        existing.title = raw.title
        existing.description = raw.description
        existing.condition = raw.condition
        existing.seller_name = raw.seller_name
        existing.seller_type = raw.seller_type
        existing.location = raw.location
        existing.latitude = raw.latitude
        existing.longitude = raw.longitude
        existing.listing_url = raw.listing_url
        existing.image_url = raw.image_url
        existing.published_at = raw.published_at
        existing.scraped_at = utcnow()
        existing.is_active = True
        existing.product_id = product.id
        return existing, False

    listing = Listing(
        product_id=product.id,
        source=raw.source,
        external_id=raw.external_id,
        title=raw.title,
        description=raw.description,
        price=raw.price,
        currency=raw.currency,
        condition=raw.condition,
        seller_name=raw.seller_name,
        seller_type=raw.seller_type,
        location=raw.location,
        latitude=raw.latitude,
        longitude=raw.longitude,
        listing_url=raw.listing_url,
        image_url=raw.image_url,
        published_at=raw.published_at,
        scraped_at=utcnow(),
        is_active=True,
    )
    db.add(listing)
    db.flush()
    db.add(PriceHistory(listing_id=listing.id, price=raw.price))
    return listing, True


def store_listings(db: Session, raws: Iterable[RawListing]) -> list[Listing]:
    """Enregistre un lot d'annonces en supprimant les doublons du lot."""
    seen: set[tuple[str, str]] = set()
    stored: list[Listing] = []
    created_count = 0

    for raw in raws:
        key = (raw.source, str(raw.external_id))
        if key in seen:
            continue
        seen.add(key)
        listing, created = upsert_listing(db, raw)
        stored.append(listing)
        created_count += int(created)

    db.commit()
    logger.info(
        "Annonces enregistrees : %d nouvelles, %d mises a jour.",
        created_count,
        len(stored) - created_count,
    )
    return stored


def get_listing(db: Session, listing_id: int) -> Listing | None:
    """Retourne une annonce par son identifiant."""
    return db.get(Listing, listing_id)


def get_product(db: Session, product_id: int) -> Product | None:
    """Retourne un produit par son identifiant."""
    return db.get(Product, product_id)


def get_price_history(db: Session, listing_id: int) -> list[PriceHistory]:
    """Historique des prix d'une annonce, du plus ancien au plus recent."""
    return list(
        db.execute(
            select(PriceHistory)
            .where(PriceHistory.listing_id == listing_id)
            .order_by(PriceHistory.recorded_at)
        ).scalars()
    )


def query_listings(
    db: Session,
    query: str | None = None,
    location: str | None = None,
    category: str | None = None,
    condition: str | None = None,
    source: str | None = None,
    min_price: float | None = None,
    max_price: float | None = None,
    product_id: int | None = None,
    active_only: bool = True,
    limit: int = 500,
    offset: int = 0,
) -> list[Listing]:
    """Recherche paginee en base, insensible a la casse.

    Toutes les valeurs passent par les parametres lies de SQLAlchemy : aucune
    interpolation de chaine, donc aucune injection SQL possible.
    """
    statement = select(Listing)

    if active_only:
        statement = statement.where(Listing.is_active.is_(True))
    if product_id is not None:
        statement = statement.where(Listing.product_id == product_id)
    if query:
        pattern = f"%{query.strip().lower()}%"
        statement = statement.where(func.lower(Listing.title).like(pattern))
    if location:
        statement = statement.where(func.lower(Listing.location) == location.strip().lower())
    if condition and condition.lower() not in {"all", "tous"}:
        statement = statement.where(Listing.condition == condition)
    if source:
        statement = statement.where(Listing.source == source)
    if min_price is not None:
        statement = statement.where(Listing.price >= min_price)
    if max_price is not None:
        statement = statement.where(Listing.price <= max_price)
    if category:
        statement = statement.join(Product, Listing.product_id == Product.id).where(
            func.lower(Product.category) == category.strip().lower()
        )

    statement = statement.order_by(Listing.scraped_at.desc()).limit(limit).offset(offset)
    return list(db.execute(statement).scalars())


def count_listings(db: Session, active_only: bool = True) -> int:
    """Nombre total d'annonces en base."""
    statement = select(func.count(Listing.id))
    if active_only:
        statement = statement.where(Listing.is_active.is_(True))
    return int(db.execute(statement).scalar_one())


def listing_to_dict(listing: Listing) -> dict[str, Any]:
    """Serialise une annonce pour l'API et les gabarits."""
    return {
        "id": listing.id,
        "product_id": listing.product_id,
        "source": listing.source,
        "external_id": listing.external_id,
        "title": listing.title,
        "description": listing.description,
        "price": round(float(listing.price), 2),
        "currency": listing.currency,
        "condition": listing.condition,
        "seller_name": listing.seller_name,
        "seller_type": listing.seller_type,
        "location": listing.location,
        "latitude": listing.latitude,
        "longitude": listing.longitude,
        "listing_url": listing.listing_url,
        "image_url": listing.image_url,
        "published_at": listing.published_at.isoformat() if listing.published_at else None,
        "scraped_at": listing.scraped_at.isoformat() if listing.scraped_at else None,
        "is_active": listing.is_active,
    }


def product_to_dict(product: Product, listings: Sequence[Listing] | None = None) -> dict[str, Any]:
    """Serialise un produit, avec ses annonces si elles sont fournies."""
    data: dict[str, Any] = {
        "id": product.id,
        "name": product.name,
        "normalized_name": product.normalized_name,
        "brand": product.brand,
        "model": product.model,
        "category": product.category,
        "subcategory": product.subcategory,
        "description": product.description,
        "created_at": product.created_at.isoformat() if product.created_at else None,
        "updated_at": product.updated_at.isoformat() if product.updated_at else None,
    }
    if listings is not None:
        data["listings"] = [listing_to_dict(listing) for listing in listings]
        data["listings_count"] = len(listings)
    return data


def search_products(db: Session, query: str | None = None, limit: int = 50) -> list[Product]:
    """Recherche de produits par nom, insensible a la casse."""
    statement = select(Product)
    if query:
        pattern = f"%{query.strip().lower()}%"
        statement = statement.where(
            func.lower(Product.name).like(pattern)
            | func.lower(Product.normalized_name).like(pattern)
        )
    statement = statement.order_by(Product.updated_at.desc()).limit(limit)
    return list(db.execute(statement).scalars())
