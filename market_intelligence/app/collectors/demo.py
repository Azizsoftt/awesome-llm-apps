"""Collector de demonstration.

Il fournit un jeu de donnees realiste (plus de 150 annonces reparties sur les
principales villes marocaines) afin de pouvoir utiliser et tester l'ensemble de
la chaine -- collecte, normalisation, deduplication, analyse, tableau de bord --
sans dependre d'une source externe.

Le jeu de donnees est genere de facon deterministe (graine fixe) : deux
executions produisent exactement les memes annonces, ce qui rend les tests
reproductibles.
"""

from __future__ import annotations

import random
from datetime import datetime, timedelta
from typing import Any

from app.collectors.base import BaseCollector, RawListing
from app.services.normalization import matches_query, normalize_text

SOURCE_NAME = "demo"

#: Villes marocaines couvertes par le jeu de demonstration.
DEMO_CITIES: dict[str, tuple[float, float]] = {
    "Casablanca": (33.5731, -7.5898),
    "Rabat": (34.0209, -6.8416),
    "Marrakech": (31.6295, -7.9811),
    "Tanger": (35.7595, -5.8340),
    "Fes": (34.0331, -5.0003),
    "Agadir": (30.4278, -9.5981),
}

#: Catalogue produit : libelle, marque, modele, categorie, prix de reference.
DEMO_CATALOG: list[dict[str, Any]] = [
    {
        "title": "iPhone 13 128GB",
        "brand": "Apple",
        "model": "iPhone 13",
        "category": "Telephonie",
        "subcategory": "Smartphone",
        "base_price": 3400.0,
        "variants": [
            "iPhone 13 128GB",
            "iphone13 128 go",
            "Apple iPhone 13 128GB comme neuf",
            "IPHONE 13 128 GB batterie 89%",
        ],
    },
    {
        "title": "iPhone 13 Pro 256GB",
        "brand": "Apple",
        "model": "iPhone 13 Pro",
        "category": "Telephonie",
        "subcategory": "Smartphone",
        "base_price": 5200.0,
        "variants": [
            "iPhone 13 Pro 256GB",
            "Apple iPhone 13 Pro 256 Go",
            "iPhone 13 Pro 256 Go occasion",
        ],
    },
    {
        "title": "Samsung Galaxy S23 256GB",
        "brand": "Samsung",
        "model": "Galaxy S23",
        "category": "Telephonie",
        "subcategory": "Smartphone",
        "base_price": 4200.0,
        "variants": [
            "Samsung S23 256GB",
            "Galaxy S23 comme neuf",
            "SAMSUNG GALAXY S23 256 Go",
        ],
    },
    {
        "title": "PlayStation 5 Standard",
        "brand": "Sony",
        "model": "PS5",
        "category": "Jeux video",
        "subcategory": "Console",
        "base_price": 4600.0,
        "variants": [
            "PS5 Standard avec 2 manettes",
            "PlayStation 5 edition disque",
            "ps5 slim comme neuve",
        ],
    },
    {
        "title": "PC Gamer RTX 4060",
        "brand": "Custom",
        "model": "RTX 4060",
        "category": "Informatique",
        "subcategory": "PC Gamer",
        "base_price": 9800.0,
        "variants": [
            "PC Gamer RTX 4060 i5 16GB",
            "pc gamer rtx4060 ryzen 5",
            "PC GAMER RTX 4060 32GB RAM",
        ],
    },
    {
        "title": "Carte graphique RTX 4060",
        "brand": "Nvidia",
        "model": "RTX 4060",
        "category": "Informatique",
        "subcategory": "Composant",
        "base_price": 3300.0,
        "variants": [
            "RTX 4060 8GB",
            "Nvidia RTX 4060 sous garantie",
            "carte graphique rtx 4060",
        ],
    },
    {
        "title": "MacBook Air M2",
        "brand": "Apple",
        "model": "MacBook Air M2",
        "category": "Informatique",
        "subcategory": "Ordinateur portable",
        "base_price": 10500.0,
        "variants": [
            "MacBook Air M2 256GB",
            "macbook air m2 8/256",
            "Apple MacBook Air M2 2023",
        ],
    },
    {
        "title": "Climatiseur 12000 BTU",
        "brand": "LG",
        "model": "12000 BTU",
        "category": "Electromenager",
        "subcategory": "Climatisation",
        "base_price": 4300.0,
        "variants": [
            "Climatiseur 12000 BTU inverter",
            "climatiseur 12000 btu neuf",
            "Clim 12000 BTU avec installation",
        ],
    },
    {
        "title": "TV Samsung 55 pouces 4K",
        "brand": "Samsung",
        "model": "TV 55 4K",
        "category": "Image et son",
        "subcategory": "Televiseur",
        "base_price": 5400.0,
        "variants": [
            "TV Samsung 55 pouces 4K UHD",
            "tv samsung 55 smart tv",
            "Televiseur Samsung 55 4K",
        ],
    },
    {
        "title": "Machine a laver 9kg",
        "brand": "Bosch",
        "model": "9kg",
        "category": "Electromenager",
        "subcategory": "Lavage",
        "base_price": 3600.0,
        "variants": [
            "Machine a laver 9kg Bosch",
            "machine a laver 9 kg automatique",
            "Machine à laver 9kg comme neuve",
        ],
    },
]

_CONDITIONS = ["new", "like_new", "used", "used", "used", "refurbished"]
_SELLER_TYPES = ["individual", "individual", "individual", "professional"]
_SELLER_NAMES = [
    "Youssef B.", "Sara M.", "Hicham T.", "Nadia L.", "Karim A.", "Imane R.",
    "Omar Z.", "Fatima E.", "Mehdi K.", "Salma D.", "TechStore Maroc",
    "Digital Shop", "Souk Electro", "Anouar H.", "Yasmine F.", "Rachid O.",
]

#: Multiplicateur de prix moyen par ville (pouvoir d'achat et concurrence).
_CITY_FACTOR = {
    "Casablanca": 1.00,
    "Rabat": 1.03,
    "Marrakech": 1.05,
    "Tanger": 0.97,
    "Fes": 0.94,
    "Agadir": 0.99,
}

#: Multiplicateur de prix selon l'etat declare.
_CONDITION_FACTOR = {
    "new": 1.18,
    "like_new": 1.06,
    "used": 0.93,
    "refurbished": 0.88,
}


def _build_dataset(seed: int = 42) -> list[RawListing]:
    """Construit le jeu d'annonces de demonstration de maniere deterministe."""
    rng = random.Random(seed)
    reference = datetime(2026, 8, 1, 12, 0, 0)
    listings: list[RawListing] = []
    counter = 0

    for product in DEMO_CATALOG:
        for city, (lat, lon) in DEMO_CITIES.items():
            # 2 a 4 annonces par produit et par ville : >150 annonces au total.
            for _ in range(rng.randint(2, 4)):
                counter += 1
                condition = rng.choice(_CONDITIONS)
                factor = _CONDITION_FACTOR[condition] * _CITY_FACTOR[city]
                # Bruit de marche : +/- 12 % autour du prix de reference.
                noise = rng.uniform(-0.12, 0.12)
                price = product["base_price"] * factor * (1 + noise)
                # Quelques bonnes affaires volontairement sous le marche.
                if rng.random() < 0.12:
                    price *= rng.uniform(0.72, 0.84)
                price = round(price / 10) * 10

                title = rng.choice(product["variants"])
                seller = rng.choice(_SELLER_NAMES)
                seller_type = (
                    "professional"
                    if any(word in seller for word in ("Store", "Shop", "Souk"))
                    else rng.choice(_SELLER_TYPES)
                )
                published = reference - timedelta(
                    days=rng.randint(0, 45), hours=rng.randint(0, 23)
                )
                listings.append(
                    RawListing(
                        source=SOURCE_NAME,
                        external_id=f"demo-{counter:04d}",
                        title=title,
                        description=(
                            f"{product['title']} en etat {condition.replace('_', ' ')}. "
                            f"Disponible a {city}. Prix negociable, remise en main propre."
                        ),
                        price=float(price),
                        currency="MAD",
                        condition=condition,
                        seller_name=seller,
                        seller_type=seller_type,
                        location=city,
                        # Dispersion geographique autour du centre-ville.
                        latitude=round(lat + rng.uniform(-0.05, 0.05), 6),
                        longitude=round(lon + rng.uniform(-0.05, 0.05), 6),
                        listing_url=f"https://example.local/demo/listing/{counter:04d}",
                        image_url=None,
                        published_at=published,
                        extra={
                            "brand": product["brand"],
                            "model": product["model"],
                            "category": product["category"],
                            "subcategory": product["subcategory"],
                            "reference_price": product["base_price"],
                        },
                    )
                )
    return listings


#: Jeu de donnees calcule une seule fois au chargement du module.
DEMO_LISTINGS: list[RawListing] = _build_dataset()


class DemoCollector(BaseCollector):
    """Source locale hors ligne, activee par defaut."""

    name = SOURCE_NAME
    label = "Jeu de donnees de demonstration"
    enabled_by_default = True

    def __init__(self, dataset: list[RawListing] | None = None) -> None:
        self._dataset = dataset if dataset is not None else DEMO_LISTINGS

    def is_available(self) -> bool:
        return True

    def search(
        self,
        query: str,
        location: str | None = None,
        radius_km: int | None = None,
        **kwargs: Any,
    ) -> list[RawListing]:
        """Filtre le jeu local sur la requete, la ville et la fourchette de prix."""
        city = normalize_text(location) if location else None
        results: list[RawListing] = []

        for listing in self._dataset:
            if city and normalize_text(listing.location or "") != city:
                continue
            # La correspondance porte sur le titre enrichi de la marque, du
            # modele et de la categorie, via des ensembles de mots-cles.
            searchable = " ".join(
                [
                    listing.title,
                    str(listing.extra.get("brand", "")),
                    str(listing.extra.get("model", "")),
                    str(listing.extra.get("category", "")),
                ]
            )
            if not matches_query(searchable, query):
                continue
            results.append(listing)

        results = self._filter_by_price(
            results, kwargs.get("min_price"), kwargs.get("max_price")
        )

        condition = kwargs.get("condition")
        if condition and condition.lower() not in {"all", "tous", ""}:
            results = [item for item in results if item.condition == condition]

        self._log_result(query, len(results))
        return results
