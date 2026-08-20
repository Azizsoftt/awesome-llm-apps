"""Tests de bout en bout des routes HTTP."""

from __future__ import annotations


def test_page_accueil(client):
    response = client.get("/")
    assert response.status_code == 200
    assert "Market Intelligence Engine" in response.text


def test_etat_de_sante(client):
    payload = client.get("/api/health").json()
    assert payload["status"] == "ok"
    # Sans cle API, l'application reste operationnelle.
    assert payload["ai_enabled"] is False
    assert any(collector["name"] == "demo" for collector in payload["collectors"])


def test_recherche_complete(client):
    response = client.post(
        "/api/search",
        json={"query": "iPhone 13", "location": "Casablanca", "radius_km": 50},
    )
    assert response.status_code == 200
    payload = response.json()

    stats = payload["stats"]
    assert stats["total_listings"] > 0
    assert stats["median_price"] > 0
    assert stats["average_price"] > 0
    assert stats["most_common_range"]
    assert payload["competition"]["level"] in {"LOW", "MEDIUM", "HIGH"}
    assert payload["analysis_id"] > 0
    assert payload["collectors_used"] == ["demo"]


def test_deduplication_des_annonces(client):
    """Deux recherches identiques ne doivent pas dupliquer les annonces."""
    client.post("/api/search", json={"query": "MacBook Air"})
    premier_total = client.get("/api/health").json()["listings"]
    client.post("/api/search", json={"query": "MacBook Air"})
    assert client.get("/api/health").json()["listings"] == premier_total


def test_meilleures_affaires(client):
    payload = client.get("/api/best-deals?query=iPhone 13&limit=5").json()
    assert payload["count"] <= 5
    for deal in payload["deals"]:
        assert 0 <= deal["opportunity_score"] <= 100
        assert deal["grade"] in {"Excellent", "Very Good", "Good", "Weak", "Poor"}


def test_les_affaires_sont_triees_par_score(client):
    deals = client.get("/api/best-deals?query=RTX 4060&limit=10").json()["deals"]
    scores = [deal["opportunity_score"] for deal in deals]
    assert scores == sorted(scores, reverse=True)


def test_carte_geolocalisee(client):
    payload = client.get("/api/map?query=iPhone 13").json()
    assert payload["count"] > 0
    for marker in payload["markers"]:
        assert marker["latitude"] is not None
        assert marker["longitude"] is not None


def test_detail_annonce_et_produit(client):
    listings = client.get("/api/listings?limit=1").json()["listings"]
    assert listings
    listing_id = listings[0]["id"]

    detail = client.get(f"/api/listing/{listing_id}").json()
    assert detail["id"] == listing_id
    assert detail["price_history"]

    product_id = detail["product_id"]
    produit = client.get(f"/api/product/{product_id}").json()
    assert produit["listings_count"] >= 1


def test_analyse_ia_sans_cle_reste_disponible(client):
    analysis_id = client.post("/api/search", json={"query": "PS5"}).json()["analysis_id"]
    payload = client.post("/api/analysis/ai", json={"analysis_id": analysis_id}).json()

    assert payload["ai_enabled"] is False
    assert payload["message"] == "AI Analysis unavailable"
    analyse = payload["analysis"]
    assert analyse["ai_available"] is False
    assert analyse["recommendation"] in {"BUY", "WATCH", "AVOID"}
    assert analyse["risk_level"] in {"LOW", "MEDIUM", "HIGH"}
    # Les montants proviennent des calculs Python, pas du modele.
    assert analyse["roi"] is not None


def test_cache_des_analyses_ia(client):
    analysis_id = client.post("/api/search", json={"query": "Samsung S23"}).json()["analysis_id"]
    client.post("/api/analysis/ai", json={"analysis_id": analysis_id})
    seconde = client.post("/api/analysis/ai", json={"analysis_id": analysis_id}).json()
    assert seconde["analysis"]["cached"] is True


def test_simulateur_de_rentabilite(client):
    payload = client.post(
        "/api/profitability",
        json={
            "market_price": 3579,
            "purchase_cost": 2500,
            "transport_cost": 100,
            "repair_cost": 100,
            "other_costs": 50,
            "selling_price": 3400,
        },
    ).json()
    assert payload["total_cost"] == 2750
    assert payload["gross_profit"] == 650
    assert payload["roi"] == 23.64


def test_validation_des_entrees(client):
    assert client.post("/api/search", json={"query": ""}).status_code == 422
    assert client.post(
        "/api/search", json={"query": "test", "min_price": 5000, "max_price": 100}
    ).status_code == 422
    assert client.post("/api/search", json={"query": "x" * 500}).status_code == 422
    assert client.post("/api/analysis/ai", json={"analysis_id": 999999}).status_code == 404


def test_ressources_absentes(client):
    assert client.get("/api/listing/999999").status_code == 404
    assert client.get("/listing/999999").status_code == 404
    assert client.get("/api/analysis/999999").status_code == 404


def test_protection_contre_les_injections_sql(client):
    """Une requete malveillante est traitee comme un simple texte."""
    response = client.get("/api/listings?query=' OR 1=1; DROP TABLE listings;--")
    assert response.status_code == 200
    assert response.json()["count"] == 0
    # La table existe toujours.
    assert client.get("/api/health").json()["listings"] > 0


def test_echappement_html(client):
    """Le contenu injecte dans l'URL ne doit jamais etre rendu en HTML brut."""
    response = client.get("/listings?query=<script>alert(1)</script>")
    assert response.status_code == 200
    assert "<script>alert(1)</script>" not in response.text


def test_pages_html(client):
    for path in ["/search?query=iPhone 13", "/best-deals?query=PS5", "/map?query=RTX 4060",
                 "/listings", "/api/collectors", "/api/searches"]:
        assert client.get(path).status_code == 200, path


def test_analyse_ia_reprend_les_couts_de_l_utilisateur(client):
    """L'IA doit commenter exactement la rentabilite affichee a l'ecran."""
    recherche = client.post(
        "/api/search",
        json={
            "query": "iPhone 13",
            "purchase_cost": 2500,
            "transport_cost": 100,
            "repair_cost": 100,
            "other_costs": 50,
        },
    ).json()

    payload = client.post(
        "/api/analysis/ai",
        json={
            "analysis_id": recherche["analysis_id"],
            "purchase_cost": 2500,
            "transport_cost": 100,
            "repair_cost": 100,
            "other_costs": 50,
        },
    ).json()

    assert payload["analysis"]["roi"] == recherche["profitability"]["roi"]
    assert payload["analysis"]["estimated_profit"] == recherche["profitability"]["gross_profit"]
