"""Construction des prompts envoyes a Gemini.

Regle de conception : on n'envoie jamais de HTML brut ni la totalite des
annonces. Seul un resume compact des indicateurs deja calcules en Python est
transmis, ce qui limite le cout, la latence et les risques de fuite de donnees.
"""

from __future__ import annotations

import json
from typing import Any

#: Nombre maximal d'annonces transmises a l'IA.
MAX_BEST_LISTINGS = 8

SYSTEM_INSTRUCTION = (
    "Tu es un analyste de marche specialise dans la revente de produits "
    "d'occasion au Maroc. Tu raisonnes uniquement a partir des statistiques "
    "fournies, deja calculees. Tu ne recalcules jamais les montants et tu ne "
    "produis aucun chiffre qui contredirait les donnees transmises. "
    "Tu reponds exclusivement en francais et exclusivement en JSON valide, "
    "sans texte avant ou apres, sans bloc de code markdown."
)

#: Schema impose a la reponse du modele.
RESPONSE_SCHEMA: dict[str, Any] = {
    "market_summary": "",
    "competition": {"level": "LOW|MEDIUM|HIGH", "score": 0},
    "recommended_buy_price": 0,
    "recommended_sell_price": 0,
    "estimated_profit": 0,
    "profit_margin": 0,
    "roi": 0,
    "risk_level": "LOW|MEDIUM|HIGH",
    "opportunity_score": 0,
    "recommendation": "BUY|WATCH|AVOID",
    "reasoning": [],
    "risks": [],
    "advice": [],
}

#: Schema structure transmis a l'API (`responseSchema`) pour forcer le format.
GEMINI_RESPONSE_SCHEMA: dict[str, Any] = {
    "type": "OBJECT",
    "properties": {
        "market_summary": {"type": "STRING"},
        "competition": {
            "type": "OBJECT",
            "properties": {
                "level": {"type": "STRING", "enum": ["LOW", "MEDIUM", "HIGH"]},
                "score": {"type": "NUMBER"},
            },
            "required": ["level", "score"],
        },
        "recommended_buy_price": {"type": "NUMBER"},
        "recommended_sell_price": {"type": "NUMBER"},
        "estimated_profit": {"type": "NUMBER"},
        "profit_margin": {"type": "NUMBER"},
        "roi": {"type": "NUMBER"},
        "risk_level": {"type": "STRING", "enum": ["LOW", "MEDIUM", "HIGH"]},
        "opportunity_score": {"type": "NUMBER"},
        "recommendation": {"type": "STRING", "enum": ["BUY", "WATCH", "AVOID"]},
        "reasoning": {"type": "ARRAY", "items": {"type": "STRING"}},
        "risks": {"type": "ARRAY", "items": {"type": "STRING"}},
        "advice": {"type": "ARRAY", "items": {"type": "STRING"}},
    },
    "required": [
        "market_summary",
        "competition",
        "recommended_buy_price",
        "recommended_sell_price",
        "estimated_profit",
        "profit_margin",
        "roi",
        "risk_level",
        "opportunity_score",
        "recommendation",
        "reasoning",
        "risks",
        "advice",
    ],
}


def build_payload(
    product: str,
    city: str | None,
    stats: dict[str, Any],
    competition: dict[str, Any],
    profitability: dict[str, Any],
    best_listings: list[dict[str, Any]],
    currency: str = "MAD",
) -> dict[str, Any]:
    """Assemble le resume compact envoye au modele."""
    trimmed = [
        {
            "price": listing.get("price"),
            "condition": listing.get("condition"),
            "location": listing.get("location"),
            "discount_percentage": listing.get("discount_percentage"),
            "opportunity_score": listing.get("opportunity_score"),
        }
        for listing in best_listings[:MAX_BEST_LISTINGS]
    ]

    return {
        "product": product,
        "city": city or "Maroc",
        "currency": currency,
        "listings_count": stats.get("total_listings", 0),
        "unique_sellers": stats.get("unique_sellers", 0),
        "average_price": stats.get("average_price"),
        "median_price": stats.get("median_price"),
        "min_price": stats.get("min_price"),
        "max_price": stats.get("max_price"),
        "estimated_market_price": stats.get("estimated_market_price"),
        "most_common_range": stats.get("most_common_range"),
        "price_by_city": stats.get("price_by_city", {}),
        "competition": {
            "level": competition.get("level"),
            "score": competition.get("score"),
            "unique_sellers": competition.get("unique_sellers"),
            "demand_score": competition.get("demand_score"),
        },
        "computed_profitability": {
            "total_cost": profitability.get("total_cost"),
            "expected_selling_price": profitability.get("expected_selling_price"),
            "gross_profit": profitability.get("gross_profit"),
            "profit_margin": profitability.get("profit_margin"),
            "roi": profitability.get("roi"),
            "recommended_buy_price": profitability.get("recommended_buy_price"),
        },
        "best_listings": trimmed,
    }


def build_prompt(payload: dict[str, Any]) -> str:
    """Redige la consigne complete accompagnant les donnees."""
    data = json.dumps(payload, ensure_ascii=False, indent=2, default=str)
    schema = json.dumps(RESPONSE_SCHEMA, ensure_ascii=False, indent=2)
    currency = payload.get("currency", "MAD")

    return f"""{SYSTEM_INSTRUCTION}

Voici les statistiques de marche deja calculees (monnaie : {currency}) :

{data}

A partir de ces seules donnees, produis :
1. une evaluation du marche ;
2. une evaluation de la concurrence ;
3. le prix juste du produit ;
4. le meilleur prix d'achat ;
5. le prix de revente attendu ;
6. une estimation de la marge ;
7. les risques identifies ;
8. un avis sur l'interet d'investir ;
9. une recommandation finale (BUY, WATCH ou AVOID).

Contraintes :
- Reprends les montants de "computed_profitability" et de "competition" sans
  les modifier ; ton role est de les interpreter, pas de les recalculer.
- "opportunity_score" est un entier de 0 a 100.
- "reasoning", "risks" et "advice" contiennent chacun 2 a 5 phrases courtes.
- Reponds uniquement avec un objet JSON respectant exactement ce schema :

{schema}
"""


def fallback_response(
    stats: dict[str, Any],
    competition: dict[str, Any],
    profitability: dict[str, Any],
    opportunity: float = 0.0,
    reason: str = "AI Analysis unavailable",
) -> dict[str, Any]:
    """Reponse de repli quand l'IA est indisponible.

    L'application reste pleinement fonctionnelle : les chiffres proviennent
    des calculs Python, seul le commentaire qualitatif est absent.
    """
    roi = profitability.get("roi") or 0.0
    if roi >= 25 and opportunity >= 70:
        recommendation = "BUY"
    elif roi >= 10 or opportunity >= 50:
        recommendation = "WATCH"
    else:
        recommendation = "AVOID"

    level = competition.get("level") or "MEDIUM"
    risk_level = {"LOW": "LOW", "MEDIUM": "MEDIUM", "HIGH": "HIGH"}.get(level, "MEDIUM")

    return {
        "market_summary": (
            f"{reason}. Analyse statistique seule : {stats.get('total_listings', 0)} annonces, "
            f"prix median {stats.get('median_price')} {stats.get('currency', 'MAD')}, "
            f"fourchette la plus frequente {stats.get('most_common_range') or 'non determinee'}."
        ),
        "competition": {
            "level": level,
            "score": round(float(competition.get("score") or 0.0)),
        },
        "recommended_buy_price": profitability.get("recommended_buy_price") or 0,
        "recommended_sell_price": profitability.get("expected_selling_price") or 0,
        "estimated_profit": profitability.get("gross_profit") or 0,
        "profit_margin": profitability.get("profit_margin") or 0,
        "roi": roi,
        "risk_level": risk_level,
        "opportunity_score": round(opportunity),
        "recommendation": recommendation,
        "reasoning": [
            "Indicateurs calcules en Python a partir des annonces collectees.",
            competition.get("summary") or "Concurrence evaluee sur le volume et les prix.",
            profitability.get("verdict") or "Rentabilite estimee a partir du prix de marche.",
        ],
        "risks": [
            "Commentaire qualitatif indisponible : cle GOOGLE_API_KEY non configuree ou service injoignable.",
            "Les prix affiches sont des prix demandes, pas des prix de vente confirmes.",
        ],
        "advice": [
            "Verifiez l'etat reel du produit avant tout achat.",
            "Comparez plusieurs annonces de la meme ville avant de negocier.",
        ],
        "ai_available": False,
    }
