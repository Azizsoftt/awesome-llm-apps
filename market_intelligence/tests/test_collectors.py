"""Tests des collectors et de leur registre."""

from __future__ import annotations

from app.collectors.base import BaseCollector, RawListing
from app.collectors.demo import DEMO_CITIES, DEMO_LISTINGS, DemoCollector
from app.collectors.facebook import FacebookCollector
from app.collectors.registry import available_collectors, get_collector, get_enabled_collectors


def test_le_jeu_de_demonstration_est_suffisant():
    assert len(DEMO_LISTINGS) >= 100
    villes = {listing.location for listing in DEMO_LISTINGS}
    assert villes == set(DEMO_CITIES)


def test_les_identifiants_du_jeu_de_demonstration_sont_uniques():
    identifiants = [listing.external_id for listing in DEMO_LISTINGS]
    assert len(identifiants) == len(set(identifiants))
    assert all(listing.price > 0 for listing in DEMO_LISTINGS)


def test_recherche_demo_filtre_sur_le_produit_et_la_ville():
    collector = DemoCollector()
    resultats = collector.search("iPhone 13", location="Casablanca")
    assert resultats
    assert all(item.location == "Casablanca" for item in resultats)
    assert all("iphone" in item.title.lower() for item in resultats)


def test_recherche_demo_filtre_sur_le_prix():
    collector = DemoCollector()
    resultats = collector.search("iPhone 13", min_price=3000, max_price=4000)
    assert all(3000 <= item.price <= 4000 for item in resultats)


def test_recherche_sans_correspondance():
    assert DemoCollector().search("produit totalement inexistant xyz") == []


def test_le_collector_facebook_est_inactif_sans_configuration():
    collector = FacebookCollector(feed_url=None)
    assert collector.is_available() is False
    # Inactif, il ne doit jamais faire echouer une recherche.
    assert collector.search("iPhone 13") == []


def test_le_registre_expose_les_collectors():
    noms = {entry["name"] for entry in available_collectors()}
    assert {"demo", "facebook"} <= noms
    assert isinstance(get_collector("demo"), DemoCollector)
    assert get_collector("inconnu") is None
    assert get_enabled_collectors()


def test_le_contrat_de_base_doit_etre_implemente():
    class Incomplet(BaseCollector):
        name = "incomplet"

    try:
        Incomplet().search("test")
    except NotImplementedError:
        pass
    else:  # pragma: no cover
        raise AssertionError("BaseCollector.search doit lever NotImplementedError")


def test_raw_listing_serialisable():
    listing = RawListing(source="demo", external_id="x-1", title="Test", price=100.0)
    assert listing.as_dict()["price"] == 100.0
