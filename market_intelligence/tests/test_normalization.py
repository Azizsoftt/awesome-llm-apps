"""Tests de la normalisation des libelles produits."""

from __future__ import annotations

import pytest

from app.services.normalization import (
    extract_brand,
    extract_capacity,
    guess_category,
    matches_query,
    normalize_product,
    normalize_text,
    normalized_name,
    product_signature,
    similarity,
    tokenize,
)


def test_normalize_text_ignore_casse_et_accents():
    assert normalize_text("Machine à laver") == "machine a laver"
    assert normalize_text("IPHONE") == "iphone"


def test_variantes_du_meme_produit_partagent_la_signature():
    variantes = ["iPhone 13", "iphone13", "Iphone 13 128", "Apple iPhone 13 128GB"]
    signatures = {normalized_name(variante) for variante in variantes}
    assert len(signatures) == 1


def test_produits_differents_ont_des_signatures_differentes():
    assert normalized_name("iPhone 13") != normalized_name("iPhone 13 Pro")
    assert product_signature("RTX 4060 8GB") != product_signature("PC Gamer RTX 4060 i5")


def test_product_signature_ignore_les_qualificatifs():
    signatures = {
        product_signature("PC Gamer RTX 4060 i5 16GB"),
        product_signature("PC GAMER RTX 4060 32GB RAM"),
        product_signature("pc gamer rtx4060 ryzen 5"),
    }
    assert len(signatures) == 1


def test_tokenize_recolle_les_groupes_indissociables():
    assert tokenize("PS5") == ["ps5"]
    assert "128gb" in tokenize("iPhone 13 128 GB")


@pytest.mark.parametrize(
    "titre, requete, attendu",
    [
        ("Apple iPhone 13 128GB comme neuf", "iphone 13", True),
        ("Samsung S23 256GB", "iPhone 13", False),
        ("Clim 12000 BTU avec installation", "Climatiseur", True),
        ("PS5 Standard avec 2 manettes", "PS5", True),
        ("PC Gamer RTX 4060 i5 16GB", "PS5", False),
        ("Machine à laver 9kg", "machine a laver", True),
    ],
)
def test_matches_query(titre, requete, attendu):
    assert matches_query(titre, requete) is attendu


def test_extraction_marque_categorie_capacite():
    assert extract_brand("Apple iPhone 13") == "Apple"
    assert extract_brand("Nvidia RTX 4060") == "Nvidia"
    assert extract_capacity("iPhone 13 128GB") == "128gb"
    assert guess_category("iPhone 13 128GB") == "Telephonie"


def test_normalize_product_retourne_une_fiche_complete():
    produit = normalize_product("Apple iPhone 13 128GB")
    assert produit.brand == "Apple"
    assert produit.category == "Telephonie"
    assert produit.normalized_name


def test_similarity_bornee():
    assert similarity("iPhone 13", "iPhone 13") == 1.0
    assert similarity("iPhone 13", "Machine a laver") == 0.0
    assert 0.0 < similarity("iPhone 13 128GB", "iPhone 13") < 1.0
