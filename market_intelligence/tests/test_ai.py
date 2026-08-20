"""Tests de l'integration IA, sans aucun appel reseau reel."""

from __future__ import annotations

import json

import pytest

from app.ai.gemini import GeminiClient, GeminiUnavailable
from app.ai.prompts import build_payload, build_prompt, fallback_response

STATS = {
    "total_listings": 143,
    "unique_sellers": 88,
    "average_price": 3420,
    "median_price": 3350,
    "min_price": 2700,
    "max_price": 4200,
    "estimated_market_price": 3350,
    "most_common_range": "2 900 - 3 200",
    "currency": "MAD",
    "price_by_city": {"Casablanca": {"count": 40, "average_price": 3400}},
}
COMPETITION = {"level": "MEDIUM", "score": 55.0, "unique_sellers": 88,
               "demand_score": 60.0, "summary": "Concurrence moderee."}
PROFITABILITY = {"total_cost": 2750, "expected_selling_price": 3400, "gross_profit": 650,
                 "profit_margin": 19.12, "roi": 23.64, "recommended_buy_price": 2402,
                 "verdict": "Rentabilite correcte."}
BEST = [{"price": 2700, "condition": "used", "location": "Casablanca",
         "discount_percentage": 19.4, "opportunity_score": 91}]


class FakeResponse:
    """Reponse HTTP factice imitant l'API Gemini."""

    def __init__(self, payload, status_code=200):
        self._payload = payload
        self.status_code = status_code

    def json(self):
        return self._payload


class FakeSession:
    """Session qui renvoie une reponse preparee sans sortir sur le reseau."""

    def __init__(self, response):
        self._response = response
        self.calls = []

    def post(self, url, json=None, headers=None, timeout=None):  # noqa: A002
        self.calls.append({"url": url, "headers": headers, "body": json})
        return self._response


def gemini_payload(content: dict) -> dict:
    return {"candidates": [{"content": {"parts": [{"text": json.dumps(content)}]}}]}


MODEL_ANSWER = {
    "market_summary": "Marche actif et liquide a Casablanca.",
    "competition": {"level": "HIGH", "score": 99},
    "recommended_buy_price": 999,
    "recommended_sell_price": 999,
    "estimated_profit": 999,
    "profit_margin": 999,
    "roi": 999,
    "risk_level": "LOW",
    "opportunity_score": 88,
    "recommendation": "BUY",
    "reasoning": ["Prix median stable."],
    "risks": ["Etat du materiel a verifier."],
    "advice": ["Negocier sous 2 800 DH."],
}


# -- Prompts ----------------------------------------------------------------


def test_le_prompt_reste_compact():
    payload = build_payload("iPhone 13 128GB", "Casablanca", STATS, COMPETITION,
                            PROFITABILITY, BEST * 30)
    # Seules les meilleures annonces sont transmises, jamais tout le corpus.
    assert len(payload["best_listings"]) <= 8
    prompt = build_prompt(payload)
    assert len(prompt) < 8000
    assert "iPhone 13 128GB" in prompt
    assert "<html" not in prompt.lower()


def test_la_reponse_de_repli_est_complete():
    result = fallback_response(STATS, COMPETITION, PROFITABILITY, opportunity=91)
    assert result["ai_available"] is False
    assert result["recommendation"] in {"BUY", "WATCH", "AVOID"}
    assert result["roi"] == 23.64
    assert "AI Analysis unavailable" in result["market_summary"]
    for key in ("reasoning", "risks", "advice"):
        assert isinstance(result[key], list) and result[key]


# -- Client -----------------------------------------------------------------


def test_sans_cle_le_client_renvoie_le_repli():
    client = GeminiClient(api_key=None)
    assert client.available is False
    result, prompt = client.analyze("iPhone 13", "Casablanca", STATS, COMPETITION,
                                    PROFITABILITY, BEST)
    assert result["ai_available"] is False
    assert prompt


def test_appel_reussi_et_montants_imposes_par_python():
    client = GeminiClient(api_key="cle-de-test")
    client.session = FakeSession(FakeResponse(gemini_payload(MODEL_ANSWER)))

    result, _ = client.analyze("iPhone 13", "Casablanca", STATS, COMPETITION,
                               PROFITABILITY, BEST)

    assert result["ai_available"] is True
    assert result["market_summary"] == MODEL_ANSWER["market_summary"]
    # Le modele proposait 999 partout : les calculs Python font autorite.
    assert result["roi"] == 23.64
    assert result["estimated_profit"] == 650
    assert result["recommended_buy_price"] == 2402
    assert result["competition"]["level"] == "MEDIUM"


def test_la_cle_voyage_dans_un_entete_et_jamais_dans_l_url():
    client = GeminiClient(api_key="cle-secrete")
    session = FakeSession(FakeResponse(gemini_payload(MODEL_ANSWER)))
    client.session = session
    client.analyze("iPhone 13", None, STATS, COMPETITION, PROFITABILITY, BEST)

    call = session.calls[0]
    assert "cle-secrete" not in call["url"]
    assert call["headers"]["x-goog-api-key"] == "cle-secrete"


@pytest.mark.parametrize("status_code", [401, 429, 500])
def test_les_erreurs_http_basculent_sur_le_repli(status_code):
    client = GeminiClient(api_key="cle-de-test")
    client.session = FakeSession(FakeResponse({}, status_code=status_code))
    result, _ = client.analyze("iPhone 13", None, STATS, COMPETITION, PROFITABILITY, BEST)
    assert result["ai_available"] is False


def test_reponse_non_json_basculee_sur_le_repli():
    client = GeminiClient(api_key="cle-de-test")
    payload = {"candidates": [{"content": {"parts": [{"text": "pas du json"}]}}]}
    client.session = FakeSession(FakeResponse(payload))
    result, _ = client.analyze("iPhone 13", None, STATS, COMPETITION, PROFITABILITY, BEST)
    assert result["ai_available"] is False


def test_json_entoure_de_texte_est_recupere():
    texte = "Voici l'analyse :\n```json\n" + json.dumps(MODEL_ANSWER) + "\n```"
    payload = {"candidates": [{"content": {"parts": [{"text": texte}]}}]}
    client = GeminiClient(api_key="cle-de-test")
    client.session = FakeSession(FakeResponse(payload))
    result, _ = client.analyze("iPhone 13", None, STATS, COMPETITION, PROFITABILITY, BEST)
    assert result["ai_available"] is True
    assert result["recommendation"] == "BUY"


def test_valeurs_hors_schema_normalisees():
    reponse = dict(MODEL_ANSWER, risk_level="EXTREME", recommendation="PEUT-ETRE",
                   opportunity_score=250, reasoning="une seule phrase")
    client = GeminiClient(api_key="cle-de-test")
    client.session = FakeSession(FakeResponse(gemini_payload(reponse)))
    result, _ = client.analyze("iPhone 13", None, STATS, COMPETITION, PROFITABILITY, BEST)

    assert result["risk_level"] == "MEDIUM"
    assert result["recommendation"] == "WATCH"
    assert result["opportunity_score"] == 100
    assert result["reasoning"] == ["une seule phrase"]


def test_client_sans_cle_leve_une_erreur_explicite():
    with pytest.raises(GeminiUnavailable):
        GeminiClient(api_key=None)._call("prompt")
