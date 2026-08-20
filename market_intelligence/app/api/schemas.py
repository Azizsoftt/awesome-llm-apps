"""Schemas Pydantic : validation des entrees et forme des reponses JSON.

Toute donnee entrante est validee ici (types, bornes, longueurs) avant
d'atteindre la couche metier ou la base de donnees.
"""

from __future__ import annotations

from typing import Any

from pydantic import BaseModel, Field, field_validator, model_validator

#: Etats acceptes pour une annonce.
CONDITIONS = ("all", "new", "like_new", "used", "refurbished")


class SearchRequest(BaseModel):
    """Criteres de recherche envoyes par l'interface ou par l'API."""

    query: str = Field(..., min_length=1, max_length=120, description="Produit recherche")
    category: str | None = Field(default=None, max_length=80)
    location: str | None = Field(default=None, max_length=80)
    radius_km: int | None = Field(default=10, ge=0, le=500)
    min_price: float | None = Field(default=None, ge=0, le=10_000_000)
    max_price: float | None = Field(default=None, ge=0, le=10_000_000)
    condition: str | None = Field(default="all", max_length=20)

    purchase_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    transport_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    repair_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    other_costs: float | None = Field(default=None, ge=0, le=10_000_000)

    use_ai: bool = False

    @field_validator("query")
    @classmethod
    def _clean_query(cls, value: str) -> str:
        cleaned = " ".join(str(value).split())
        if not cleaned:
            raise ValueError("La requete ne peut pas etre vide.")
        return cleaned

    @field_validator("category", "location", mode="before")
    @classmethod
    def _clean_optional(cls, value: Any) -> Any:
        if value is None:
            return None
        cleaned = " ".join(str(value).split())
        return cleaned or None

    @field_validator("condition")
    @classmethod
    def _check_condition(cls, value: str | None) -> str | None:
        if value is None:
            return "all"
        normalized = value.strip().lower()
        if normalized not in CONDITIONS:
            raise ValueError(f"Etat invalide. Valeurs acceptees : {', '.join(CONDITIONS)}")
        return normalized

    @model_validator(mode="after")
    def _check_price_range(self) -> "SearchRequest":
        if (
            self.min_price is not None
            and self.max_price is not None
            and self.min_price > self.max_price
        ):
            raise ValueError("Le prix minimum ne peut pas depasser le prix maximum.")
        return self


class AIAnalysisRequest(BaseModel):
    """Demande d'analyse qualitative par l'IA.

    Les couts sont facultatifs : transmis, ils permettent a l'analyse IA de
    reprendre exactement la rentabilite affichee lors de la recherche.
    """

    analysis_id: int = Field(..., ge=1)
    force_refresh: bool = Field(
        default=False, description="Ignore le cache et relance un appel au modele."
    )
    purchase_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    transport_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    repair_cost: float | None = Field(default=None, ge=0, le=10_000_000)
    other_costs: float | None = Field(default=None, ge=0, le=10_000_000)

    @property
    def has_costs(self) -> bool:
        return any(
            value is not None
            for value in (
                self.purchase_cost,
                self.transport_cost,
                self.repair_cost,
                self.other_costs,
            )
        )


class ProfitabilityRequest(BaseModel):
    """Simulation de rentabilite independante d'une recherche."""

    market_price: float = Field(..., gt=0, le=10_000_000)
    purchase_cost: float = Field(default=0, ge=0, le=10_000_000)
    transport_cost: float = Field(default=0, ge=0, le=10_000_000)
    repair_cost: float = Field(default=0, ge=0, le=10_000_000)
    other_costs: float = Field(default=0, ge=0, le=10_000_000)
    selling_price: float | None = Field(default=None, ge=0, le=10_000_000)


class ListingOut(BaseModel):
    """Annonce telle qu'exposee par l'API."""

    id: int
    source: str
    title: str
    price: float
    currency: str
    condition: str | None = None
    seller_name: str | None = None
    seller_type: str | None = None
    location: str | None = None
    latitude: float | None = None
    longitude: float | None = None
    listing_url: str | None = None
    image_url: str | None = None
    published_at: str | None = None
    scraped_at: str | None = None


class CompetitionOut(BaseModel):
    """Bloc concurrence renvoye par l'API."""

    score: float
    level: str
    total_listings: int
    unique_sellers: int
    summary: str


class AIResponse(BaseModel):
    """Schema impose a la reponse de l'IA (identique cote Gemini et cote repli)."""

    market_summary: str = ""
    competition: dict[str, Any] = Field(default_factory=dict)
    recommended_buy_price: float = 0
    recommended_sell_price: float = 0
    estimated_profit: float = 0
    profit_margin: float = 0
    roi: float = 0
    risk_level: str = "MEDIUM"
    opportunity_score: int = 0
    recommendation: str = "WATCH"
    reasoning: list[str] = Field(default_factory=list)
    risks: list[str] = Field(default_factory=list)
    advice: list[str] = Field(default_factory=list)
    ai_available: bool = False
    cached: bool = False


class SearchResponse(BaseModel):
    """Reponse complete d'une recherche."""

    search_id: int
    analysis_id: int
    parameters: dict[str, Any]
    stats: dict[str, Any]
    competition: dict[str, Any]
    profitability: dict[str, Any]
    listings: list[dict[str, Any]] = Field(default_factory=list)
    best_deals: list[dict[str, Any]] = Field(default_factory=list)
    opportunity_score: float = 0
    estimated_profit: float = 0
    currency: str = "MAD"
    collectors_used: list[str] = Field(default_factory=list)
    ai: dict[str, Any] | None = None


class HealthResponse(BaseModel):
    """Etat de sante de l'application."""

    status: str
    version: str
    database: str
    listings: int
    ai_enabled: bool
    collectors: list[dict[str, Any]] = Field(default_factory=list)
