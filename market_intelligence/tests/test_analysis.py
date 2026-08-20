"""Tests des calculs statistiques et financiers."""

from __future__ import annotations

from datetime import datetime, timedelta
from types import SimpleNamespace

from app.analysis.competition import HIGH, LOW, analyze_competition, level_from_score
from app.analysis.pricing import (
    analyze_pricing,
    estimate_market_price,
    market_price_by_product,
    percentile,
    remove_outliers,
)
from app.analysis.profitability import analyze_profitability, expected_selling_price
from app.analysis.scoring import (
    best_deals,
    discount_percentage,
    grade_for,
    global_opportunity_score,
    score_listings,
)


def fake_listing(price, title="iPhone 13 128GB", seller="Vendeur", city="Casablanca",
                 condition="used", seller_type="individual", days_ago=2, listing_id=1):
    """Construit une annonce factice compatible avec les fonctions d'analyse."""
    moment = datetime(2026, 8, 1) - timedelta(days=days_ago)
    return SimpleNamespace(
        id=listing_id, title=title, price=float(price), currency="MAD",
        condition=condition, seller_name=seller, seller_type=seller_type,
        location=city, latitude=33.5, longitude=-7.6, listing_url=None,
        image_url=None, source="demo", published_at=moment, scraped_at=moment,
    )


# -- Prix -------------------------------------------------------------------


def test_statistiques_de_base():
    listings = [fake_listing(price, seller=f"V{index}", listing_id=index)
                for index, price in enumerate([3000, 3200, 3400, 3600, 3800])]
    stats = analyze_pricing(listings)
    assert stats.total_listings == 5
    assert stats.unique_sellers == 5
    assert stats.min_price == 3000
    assert stats.max_price == 3800
    assert stats.average_price == 3400
    assert stats.median_price == 3400
    assert stats.most_common_range


def test_percentile_et_valeurs_aberrantes():
    prices = [3000, 3100, 3200, 3300, 3400, 90000]
    assert percentile(prices, 0.5) == 3250
    assert 90000 not in remove_outliers(prices)
    # La mediane robuste reste dans la zone reelle du marche.
    assert 3000 <= estimate_market_price(prices) <= 3400


def test_distribution_et_prix_par_ville():
    listings = [fake_listing(3000 + index * 100, city="Rabat" if index % 2 else "Casablanca",
                             seller=f"V{index}", listing_id=index) for index in range(10)]
    stats = analyze_pricing(listings)
    assert sum(bucket.count for bucket in stats.distribution) == 10
    assert set(stats.price_by_city) == {"Casablanca", "Rabat"}
    assert stats.price_history


def test_prix_de_marche_par_produit():
    listings = [fake_listing(3300, title="RTX 4060 8GB", listing_id=index) for index in range(6)]
    listings += [fake_listing(9800, title="PC Gamer RTX 4060 i5", listing_id=100 + index)
                 for index in range(6)]
    prices = market_price_by_product(listings)
    assert len(prices) == 2
    assert min(prices.values()) < 5000 < max(prices.values())


def test_analyse_sans_annonce():
    stats = analyze_pricing([])
    assert stats.total_listings == 0
    assert stats.median_price is None


# -- Concurrence ------------------------------------------------------------


def test_niveaux_de_concurrence():
    assert level_from_score(10) == LOW
    assert level_from_score(95) == HIGH


def test_concurrence_forte_sur_marche_sature():
    listings = [fake_listing(3400, seller=f"Vendeur {index}", listing_id=index)
                for index in range(150)]
    result = analyze_competition(listings)
    assert result.total_listings == 150
    assert result.score > 50
    assert result.level in {"MEDIUM", "HIGH"}


def test_concurrence_faible_sur_petit_marche():
    listings = [fake_listing(3000 + index * 400, seller=f"V{index}", listing_id=index)
                for index in range(3)]
    assert analyze_competition(listings).level == LOW


# -- Rentabilite ------------------------------------------------------------


def test_exemple_de_rentabilite_du_cahier_des_charges():
    result = analyze_profitability(
        market_price=3579, purchase_cost=2500, transport_cost=100,
        repair_cost=100, other_costs=50, selling_price=3400,
    )
    assert result.costs.total_cost == 2750
    assert result.gross_profit == 650
    assert result.roi == 23.64
    assert result.is_profitable


def test_operation_deficitaire():
    result = analyze_profitability(market_price=3000, purchase_cost=3500, selling_price=2800)
    assert result.gross_profit < 0
    assert not result.is_profitable


def test_prix_de_revente_sous_le_marche():
    assert expected_selling_price(4000) < 4000


# -- Scoring ----------------------------------------------------------------


def test_calcul_de_la_remise():
    assert round(discount_percentage(3500, 2700), 2) == 22.86


def test_grille_de_notation():
    assert grade_for(95)[0] == "Excellent"
    assert grade_for(80)[0] == "Very Good"
    assert grade_for(65)[0] == "Good"
    assert grade_for(45)[0] == "Weak"
    assert grade_for(10)[0] == "Poor"


def test_les_annonces_sont_triees_par_opportunite():
    listings = [fake_listing(price, listing_id=index)
                for index, price in enumerate([3500, 2700, 4200])]
    scored = score_listings(listings, market_price=3500)
    assert scored[0].listing.price == 2700
    assert scored[0].opportunity_score > scored[-1].opportunity_score
    assert global_opportunity_score(scored) > 0


def test_meilleures_affaires_sous_le_prix_de_marche():
    listings = [fake_listing(price, listing_id=index)
                for index, price in enumerate([3500, 3400, 2500, 3600])]
    deals = best_deals(listings, market_price=3500, limit=2)
    assert deals[0].listing.price == 2500
    assert deals[0].discount_percentage > 20
    assert len(deals) <= 2


def test_scoring_par_groupe_de_produits():
    gpu = fake_listing(2600, title="RTX 4060 8GB", listing_id=1)
    pc = fake_listing(7000, title="PC Gamer RTX 4060 i5", listing_id=2)
    group_prices = {"4060 rtx": 3300.0, "4060 gamer pc rtx": 9800.0}
    scored = score_listings([gpu, pc], market_price=5000, group_prices=group_prices)
    references = {item.listing.id: item.market_price for item in scored}
    assert references[1] == 3300.0
    assert references[2] == 9800.0
