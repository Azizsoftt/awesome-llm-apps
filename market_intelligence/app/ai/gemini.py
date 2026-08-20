"""Client Google Gemini (facultatif).

L'application ne depend jamais de l'IA : si `GOOGLE_API_KEY` est absente ou si
le service est injoignable, la recherche, les statistiques et le tableau de
bord continuent de fonctionner et l'interface affiche simplement
"AI Analysis unavailable".

La cle API n'est jamais journalisee, jamais renvoyee par l'API HTTP et jamais
stockee en base de donnees.
"""

from __future__ import annotations

import json
import re
from functools import lru_cache
from typing import Any

import requests

from app.ai.prompts import (
    GEMINI_RESPONSE_SCHEMA,
    build_payload,
    build_prompt,
    fallback_response,
)
from app.config import settings
from app.logging_config import get_logger

logger = get_logger("ai")

API_ROOT = "https://generativelanguage.googleapis.com/v1beta/models"
REQUEST_TIMEOUT = 45

_JSON_BLOCK = re.compile(r"\{.*\}", re.DOTALL)

#: Champs financiers toujours repris des calculs Python, jamais du modele.
AUTHORITATIVE_FIELDS = (
    "recommended_buy_price",
    "recommended_sell_price",
    "estimated_profit",
    "profit_margin",
    "roi",
)


class GeminiUnavailable(RuntimeError):
    """Levee lorsque l'IA ne peut pas repondre (cle absente, reseau, quota)."""


class GeminiClient:
    """Appelle l'API Gemini en HTTP et valide la reponse JSON."""

    def __init__(self, api_key: str | None = None, model: str | None = None) -> None:
        self._api_key = api_key if api_key is not None else settings.google_api_key
        self.model = model or settings.gemini_model
        self.session = requests.Session()

    @property
    def available(self) -> bool:
        return bool(self._api_key)

    # -- Appel HTTP -------------------------------------------------------

    def _endpoint(self) -> str:
        return f"{API_ROOT}/{self.model}:generateContent"

    def _call(self, prompt: str) -> str:
        """Envoie le prompt et retourne le texte brut de la reponse."""
        if not self.available:
            raise GeminiUnavailable("GOOGLE_API_KEY non configuree.")

        body = {
            "contents": [{"role": "user", "parts": [{"text": prompt}]}],
            "generationConfig": {
                "temperature": 0.3,
                "maxOutputTokens": 2048,
                "responseMimeType": "application/json",
                "responseSchema": GEMINI_RESPONSE_SCHEMA,
            },
        }
        try:
            # La cle voyage dans un en-tete, jamais dans l'URL (qui pourrait
            # se retrouver dans des journaux intermediaires).
            response = self.session.post(
                self._endpoint(),
                json=body,
                headers={
                    "Content-Type": "application/json",
                    "x-goog-api-key": self._api_key or "",
                },
                timeout=REQUEST_TIMEOUT,
            )
        except requests.RequestException as exc:
            raise GeminiUnavailable(f"Service Gemini injoignable : {exc}") from exc

        if response.status_code == 429:
            raise GeminiUnavailable("Quota Gemini depasse (429).")
        if response.status_code in (401, 403):
            raise GeminiUnavailable("Cle API refusee par Gemini.")
        if response.status_code >= 400:
            raise GeminiUnavailable(f"Erreur Gemini HTTP {response.status_code}.")

        try:
            data = response.json()
        except ValueError as exc:
            raise GeminiUnavailable("Reponse Gemini illisible.") from exc

        candidates = data.get("candidates") or []
        if not candidates:
            raise GeminiUnavailable("Reponse Gemini vide.")
        parts = candidates[0].get("content", {}).get("parts") or []
        text = "".join(part.get("text", "") for part in parts).strip()
        if not text:
            raise GeminiUnavailable("Reponse Gemini sans contenu exploitable.")
        return text

    # -- Traitement de la reponse ----------------------------------------

    @staticmethod
    def _parse_json(text: str) -> dict[str, Any]:
        """Extrait un objet JSON, meme s'il est entoure de texte parasite."""
        cleaned = text.strip()
        if cleaned.startswith("```"):
            cleaned = cleaned.strip("`")
            if cleaned.lower().startswith("json"):
                cleaned = cleaned[4:]
        try:
            return json.loads(cleaned)
        except json.JSONDecodeError:
            match = _JSON_BLOCK.search(cleaned)
            if not match:
                raise GeminiUnavailable("Reponse Gemini non conforme au format JSON.")
            try:
                return json.loads(match.group(0))
            except json.JSONDecodeError as exc:
                raise GeminiUnavailable("Reponse Gemini non conforme au format JSON.") from exc

    @staticmethod
    def _enforce_python_numbers(
        result: dict[str, Any],
        profitability: dict[str, Any],
        competition: dict[str, Any],
    ) -> dict[str, Any]:
        """Impose les montants calcules en Python.

        L'IA sert a interpreter le marche ; les chiffres financiers restent
        ceux du moteur statistique, quelle que soit la reponse du modele.
        """
        mapping = {
            "recommended_buy_price": profitability.get("recommended_buy_price"),
            "recommended_sell_price": profitability.get("expected_selling_price"),
            "estimated_profit": profitability.get("gross_profit"),
            "profit_margin": profitability.get("profit_margin"),
            "roi": profitability.get("roi"),
        }
        for field in AUTHORITATIVE_FIELDS:
            value = mapping.get(field)
            if value is not None:
                result[field] = value

        result["competition"] = {
            "level": competition.get("level", "MEDIUM"),
            "score": round(float(competition.get("score") or 0.0)),
        }
        return result

    @staticmethod
    def _normalize(result: dict[str, Any]) -> dict[str, Any]:
        """Complete les champs manquants et borne les valeurs attendues."""
        result.setdefault("market_summary", "")
        result.setdefault("risk_level", "MEDIUM")
        result.setdefault("recommendation", "WATCH")
        result.setdefault("opportunity_score", 0)

        if result.get("risk_level") not in {"LOW", "MEDIUM", "HIGH"}:
            result["risk_level"] = "MEDIUM"
        if result.get("recommendation") not in {"BUY", "WATCH", "AVOID"}:
            result["recommendation"] = "WATCH"

        try:
            score = float(result.get("opportunity_score") or 0)
        except (TypeError, ValueError):
            score = 0.0
        result["opportunity_score"] = int(max(0, min(100, score)))

        for key in ("reasoning", "risks", "advice"):
            value = result.get(key)
            if isinstance(value, str):
                result[key] = [value]
            elif not isinstance(value, list):
                result[key] = []
            else:
                result[key] = [str(item) for item in value if str(item).strip()]
        return result

    # -- Point d'entree ---------------------------------------------------

    def analyze(
        self,
        product: str,
        city: str | None,
        stats: dict[str, Any],
        competition: dict[str, Any],
        profitability: dict[str, Any],
        best_listings: list[dict[str, Any]],
        currency: str = "MAD",
    ) -> tuple[dict[str, Any], str]:
        """Retourne (analyse, prompt utilise).

        En cas d'indisponibilite, l'analyse de repli est renvoyee : la methode
        ne leve jamais d'exception vers l'appelant.
        """
        payload = build_payload(
            product=product,
            city=city,
            stats=stats,
            competition=competition,
            profitability=profitability,
            best_listings=best_listings,
            currency=currency,
        )
        prompt = build_prompt(payload)
        opportunity = float(
            best_listings[0].get("opportunity_score", 0.0) if best_listings else 0.0
        )

        if not self.available:
            logger.info("Analyse IA ignoree : aucune cle API configuree.")
            return (
                fallback_response(
                    stats, competition, profitability, opportunity,
                    reason="AI Analysis unavailable",
                ),
                prompt,
            )

        try:
            raw = self._call(prompt)
            result = self._parse_json(raw)
        except GeminiUnavailable as exc:
            # Le message d'erreur ne contient jamais la cle (voir _call).
            logger.warning("Analyse IA indisponible : %s", exc)
            return (
                fallback_response(
                    stats, competition, profitability, opportunity,
                    reason="AI Analysis unavailable",
                ),
                prompt,
            )

        result = self._normalize(result)
        result = self._enforce_python_numbers(result, profitability, competition)
        result["ai_available"] = True
        logger.info(
            "Analyse IA reussie (modele=%s, produit=%r, annonces=%s)",
            self.model, product, stats.get("total_listings"),
        )
        return result, prompt


@lru_cache(maxsize=1)
def get_gemini_client() -> GeminiClient:
    """Instance partagee du client Gemini."""
    return GeminiClient()
