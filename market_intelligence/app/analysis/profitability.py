"""Calcul de rentabilite : cout total, marge, ROI.

Ces calculs sont exclusivement realises en Python. L'IA ne recalcule jamais
ces montants ; elle ne fait que les commenter.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any, Sequence

#: Decote appliquee au prix de marche pour estimer un prix de revente rapide.
DEFAULT_RESALE_DISCOUNT = 0.05
#: Marge de securite retenue pour proposer un prix d'achat maximal.
DEFAULT_BUY_MARGIN = 0.22


@dataclass(slots=True)
class CostBreakdown:
    """Ensemble des couts saisis par l'utilisateur."""

    purchase_cost: float = 0.0
    transport_cost: float = 0.0
    repair_cost: float = 0.0
    other_costs: float = 0.0

    @property
    def total_cost(self) -> float:
        return round(
            self.purchase_cost + self.transport_cost + self.repair_cost + self.other_costs, 2
        )

    def as_dict(self) -> dict[str, float]:
        return {
            "purchase_cost": round(self.purchase_cost, 2),
            "transport_cost": round(self.transport_cost, 2),
            "repair_cost": round(self.repair_cost, 2),
            "other_costs": round(self.other_costs, 2),
            "total_cost": self.total_cost,
        }


@dataclass(slots=True)
class ProfitabilityResult:
    """Resultat complet de l'analyse de rentabilite."""

    costs: CostBreakdown = field(default_factory=CostBreakdown)
    expected_selling_price: float = 0.0
    gross_profit: float = 0.0
    profit_margin: float = 0.0
    roi: float = 0.0
    break_even_price: float = 0.0
    recommended_buy_price: float = 0.0
    recommended_sell_price: float = 0.0
    is_profitable: bool = False
    verdict: str = ""
    currency: str = "MAD"

    def as_dict(self) -> dict[str, Any]:
        return {
            **self.costs.as_dict(),
            "expected_selling_price": round(self.expected_selling_price, 2),
            "gross_profit": round(self.gross_profit, 2),
            "profit_margin": round(self.profit_margin, 2),
            "roi": round(self.roi, 2),
            "break_even_price": round(self.break_even_price, 2),
            "recommended_buy_price": round(self.recommended_buy_price, 2),
            "recommended_sell_price": round(self.recommended_sell_price, 2),
            "is_profitable": self.is_profitable,
            "verdict": self.verdict,
            "currency": self.currency,
        }


def _positive(value: float | None) -> float:
    """Ramene une saisie utilisateur a un montant positif exploitable."""
    if value is None:
        return 0.0
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return 0.0
    return max(0.0, amount)


def expected_selling_price(
    market_price: float | None,
    discount: float = DEFAULT_RESALE_DISCOUNT,
) -> float:
    """Prix de revente realiste : legerement sous le prix de marche.

    Vendre au prix median exact prend du temps ; une decote de 5 % traduit une
    revente dans un delai raisonnable.
    """
    if not market_price or market_price <= 0:
        return 0.0
    return round(market_price * (1 - discount), 2)


def recommended_buy_price(
    market_price: float | None,
    margin: float = DEFAULT_BUY_MARGIN,
    extra_costs: float = 0.0,
) -> float:
    """Prix d'achat maximal permettant de conserver la marge visee."""
    if not market_price or market_price <= 0:
        return 0.0
    target_sale = expected_selling_price(market_price)
    return round(max(0.0, target_sale * (1 - margin) - extra_costs), 2)


def analyze_profitability(
    market_price: float | None,
    purchase_cost: float | None = None,
    transport_cost: float | None = None,
    repair_cost: float | None = None,
    other_costs: float | None = None,
    selling_price: float | None = None,
    currency: str = "MAD",
) -> ProfitabilityResult:
    """Calcule cout total, benefice brut, marge et ROI.

    Exemple ::

        Achat 2500 + transport 100 + reparation 100 + divers 50 = 2750 DH
        Revente estimee 3400 DH  ->  benefice 650 DH  ->  ROI 23.64 %
    """
    costs = CostBreakdown(
        purchase_cost=_positive(purchase_cost),
        transport_cost=_positive(transport_cost),
        repair_cost=_positive(repair_cost),
        other_costs=_positive(other_costs),
    )
    extra_costs = costs.total_cost - costs.purchase_cost

    sale_price = _positive(selling_price) or expected_selling_price(market_price)
    total_cost = costs.total_cost
    gross_profit = round(sale_price - total_cost, 2)

    profit_margin = round(gross_profit / sale_price * 100, 2) if sale_price > 0 else 0.0
    roi = round(gross_profit / total_cost * 100, 2) if total_cost > 0 else 0.0

    buy_price = recommended_buy_price(market_price, extra_costs=extra_costs)

    if total_cost <= 0:
        verdict = "Renseignez vos couts pour obtenir une estimation de rentabilite."
    elif gross_profit <= 0:
        verdict = "Operation deficitaire : le prix d'achat est trop eleve pour ce marche."
    elif roi < 10:
        verdict = "Rentabilite faible : le gain ne couvre pas le risque et le temps investi."
    elif roi < 25:
        verdict = "Rentabilite correcte : operation interessante si la revente est rapide."
    else:
        verdict = "Bonne rentabilite : marge confortable par rapport au prix de marche."

    return ProfitabilityResult(
        costs=costs,
        expected_selling_price=sale_price,
        gross_profit=gross_profit,
        profit_margin=profit_margin,
        roi=roi,
        break_even_price=total_cost,
        recommended_buy_price=buy_price,
        recommended_sell_price=sale_price,
        is_profitable=gross_profit > 0,
        verdict=verdict,
        currency=currency,
    )


def estimate_profit_for_listings(
    listings: Sequence[Any],
    market_price: float | None,
    extra_costs: float = 0.0,
) -> float:
    """Benefice moyen attendu sur les meilleures annonces d'une recherche.

    Sert a alimenter l'indicateur `estimated_profit` du tableau de bord.
    """
    if not market_price or market_price <= 0 or not listings:
        return 0.0
    sale_price = expected_selling_price(market_price)
    profits: list[float] = []
    for listing in listings:
        price = getattr(listing, "price", None)
        if price is None:
            continue
        profits.append(sale_price - float(price) - extra_costs)
    if not profits:
        return 0.0
    positive = [profit for profit in profits if profit > 0]
    reference = positive or profits
    return round(sum(reference) / len(reference), 2)
