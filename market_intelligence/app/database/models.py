"""Modeles ORM SQLAlchemy 2.0 du Market Intelligence Engine.

Le schema est volontairement independant de toute source : ajouter un nouveau
marketplace (Avito, Jumia, Facebook...) consiste uniquement a ecrire un
collector, sans modifier ces tables.
"""

from __future__ import annotations

from datetime import datetime, timezone

from sqlalchemy import (
    Boolean,
    DateTime,
    Float,
    ForeignKey,
    Index,
    Integer,
    String,
    Text,
    UniqueConstraint,
)
from sqlalchemy.orm import Mapped, mapped_column, relationship

from app.database.connection import Base


def utcnow() -> datetime:
    """Horodatage UTC sans fuseau (stockage homogene en SQLite)."""
    return datetime.now(timezone.utc).replace(tzinfo=None)


class Product(Base):
    """Produit canonique auquel sont rattachees plusieurs annonces."""

    __tablename__ = "products"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(255), nullable=False)
    normalized_name: Mapped[str] = mapped_column(String(255), nullable=False)
    brand: Mapped[str | None] = mapped_column(String(120))
    model: Mapped[str | None] = mapped_column(String(120))
    category: Mapped[str | None] = mapped_column(String(120))
    subcategory: Mapped[str | None] = mapped_column(String(120))
    description: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    updated_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, onupdate=utcnow, nullable=False
    )

    listings: Mapped[list["Listing"]] = relationship(
        back_populates="product", cascade="all, delete-orphan"
    )

    __table_args__ = (
        Index("ix_products_normalized_name", "normalized_name"),
        Index("ix_products_brand_model", "brand", "model"),
    )

    def __repr__(self) -> str:  # pragma: no cover - aide au debogage
        return f"<Product id={self.id} name={self.name!r}>"


class Listing(Base):
    """Annonce collectee aupres d'une source de marche."""

    __tablename__ = "listings"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    product_id: Mapped[int | None] = mapped_column(
        ForeignKey("products.id", ondelete="SET NULL")
    )
    source: Mapped[str] = mapped_column(String(50), nullable=False)
    external_id: Mapped[str] = mapped_column(String(120), nullable=False)
    title: Mapped[str] = mapped_column(String(500), nullable=False)
    description: Mapped[str | None] = mapped_column(Text)
    price: Mapped[float] = mapped_column(Float, nullable=False)
    currency: Mapped[str] = mapped_column(String(10), nullable=False, default="MAD")
    condition: Mapped[str | None] = mapped_column(String(30))
    seller_name: Mapped[str | None] = mapped_column(String(180))
    seller_type: Mapped[str | None] = mapped_column(String(30))
    location: Mapped[str | None] = mapped_column(String(120))
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    listing_url: Mapped[str | None] = mapped_column(String(1000))
    image_url: Mapped[str | None] = mapped_column(String(1000))
    published_at: Mapped[datetime | None] = mapped_column(DateTime)
    scraped_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)
    is_active: Mapped[bool] = mapped_column(Boolean, default=True, nullable=False)

    product: Mapped[Product | None] = relationship(back_populates="listings")
    price_history: Mapped[list["PriceHistory"]] = relationship(
        back_populates="listing", cascade="all, delete-orphan"
    )

    __table_args__ = (
        # Empeche d'inserer deux fois la meme annonce.
        UniqueConstraint("source", "external_id", name="uq_listings_source_external_id"),
        Index("ix_listings_source", "source"),
        Index("ix_listings_price", "price"),
        Index("ix_listings_location", "location"),
        Index("ix_listings_scraped_at", "scraped_at"),
        Index("ix_listings_product_id", "product_id"),
        Index("ix_listings_external_id", "external_id"),
    )

    def __repr__(self) -> str:  # pragma: no cover
        return f"<Listing id={self.id} source={self.source} price={self.price}>"


class PriceHistory(Base):
    """Historique des prix observes pour une annonce donnee."""

    __tablename__ = "price_history"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    listing_id: Mapped[int] = mapped_column(
        ForeignKey("listings.id", ondelete="CASCADE"), nullable=False, index=True
    )
    price: Mapped[float] = mapped_column(Float, nullable=False)
    recorded_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    listing: Mapped[Listing] = relationship(back_populates="price_history")

    __table_args__ = (Index("ix_price_history_listing_recorded", "listing_id", "recorded_at"),)


class Category(Base):
    """Arborescence de categories (parent facultatif)."""

    __tablename__ = "categories"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    parent_id: Mapped[int | None] = mapped_column(ForeignKey("categories.id", ondelete="SET NULL"))
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    children: Mapped[list["Category"]] = relationship(
        back_populates="parent", cascade="all, delete-orphan"
    )
    parent: Mapped["Category | None"] = relationship(back_populates="children", remote_side=[id])


class Location(Base):
    """Ville / zone geographique de reference."""

    __tablename__ = "locations"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    name: Mapped[str] = mapped_column(String(120), nullable=False, unique=True)
    city: Mapped[str | None] = mapped_column(String(120))
    region: Mapped[str | None] = mapped_column(String(120))
    country: Mapped[str] = mapped_column(String(120), default="Morocco", nullable=False)
    latitude: Mapped[float | None] = mapped_column(Float)
    longitude: Mapped[float | None] = mapped_column(Float)
    radius_km: Mapped[int | None] = mapped_column(Integer, default=10)


class Search(Base):
    """Recherche lancee par l'utilisateur."""

    __tablename__ = "searches"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    query: Mapped[str] = mapped_column(String(255), nullable=False, index=True)
    category: Mapped[str | None] = mapped_column(String(120))
    location: Mapped[str | None] = mapped_column(String(120))
    radius_km: Mapped[int | None] = mapped_column(Integer)
    min_price: Mapped[float | None] = mapped_column(Float)
    max_price: Mapped[float | None] = mapped_column(Float)
    created_at: Mapped[datetime] = mapped_column(
        DateTime, default=utcnow, nullable=False, index=True
    )

    analyses: Mapped[list["MarketAnalysis"]] = relationship(
        back_populates="search", cascade="all, delete-orphan"
    )


class MarketAnalysis(Base):
    """Resultat de l'analyse statistique associee a une recherche."""

    __tablename__ = "market_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    search_id: Mapped[int] = mapped_column(
        ForeignKey("searches.id", ondelete="CASCADE"), nullable=False, index=True
    )
    total_listings: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    unique_sellers: Mapped[int] = mapped_column(Integer, default=0, nullable=False)
    min_price: Mapped[float | None] = mapped_column(Float)
    max_price: Mapped[float | None] = mapped_column(Float)
    average_price: Mapped[float | None] = mapped_column(Float)
    median_price: Mapped[float | None] = mapped_column(Float)
    estimated_market_price: Mapped[float | None] = mapped_column(Float)
    competition_score: Mapped[float | None] = mapped_column(Float)
    demand_score: Mapped[float | None] = mapped_column(Float)
    opportunity_score: Mapped[float | None] = mapped_column(Float)
    estimated_profit: Mapped[float | None] = mapped_column(Float)
    analysis_text: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    search: Mapped[Search] = relationship(back_populates="analyses")
    ai_analyses: Mapped[list["AIAnalysis"]] = relationship(
        back_populates="analysis", cascade="all, delete-orphan"
    )


class AIAnalysis(Base):
    """Cache des reponses IA rattachees a une analyse de marche."""

    __tablename__ = "ai_analysis"

    id: Mapped[int] = mapped_column(Integer, primary_key=True)
    analysis_id: Mapped[int] = mapped_column(
        ForeignKey("market_analysis.id", ondelete="CASCADE"), nullable=False, index=True
    )
    model: Mapped[str] = mapped_column(String(120), nullable=False)
    prompt: Mapped[str | None] = mapped_column(Text)
    response: Mapped[str | None] = mapped_column(Text)
    created_at: Mapped[datetime] = mapped_column(DateTime, default=utcnow, nullable=False)

    analysis: Mapped[MarketAnalysis] = relationship(back_populates="ai_analyses")


__all__ = [
    "Product",
    "Listing",
    "PriceHistory",
    "Category",
    "Location",
    "Search",
    "MarketAnalysis",
    "AIAnalysis",
    "utcnow",
]
