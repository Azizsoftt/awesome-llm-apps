"""Normalisation des libelles produits et deduplication.

Objectif : rattacher a un meme produit canonique des variantes ecrites
differemment par les vendeurs, par exemple ::

    "iPhone 13"  "iphone13"  "Iphone 13 128"  "Apple iPhone 13 128GB"

La strategie est volontairement simple, deterministe et sans dependance
externe : mise en minuscules, suppression des accents et de la ponctuation,
fusion des variantes connues (marques, unites de stockage, synonymes),
puis extraction d'une signature marque + modele + capacite.
"""

from __future__ import annotations

import math
import re
import unicodedata
from dataclasses import dataclass

#: Mots vides ignores lors de la comparaison de deux libelles.
STOPWORDS: set[str] = {
    "a", "au", "aux", "avec", "ce", "cet", "cette", "de", "des", "du", "en", "et",
    "la", "le", "les", "pour", "sur", "un", "une", "tres", "tres", "neuf", "neuve",
    "occasion", "etat", "comme", "vendre", "vends", "urgent", "prix", "negociable",
    "bon", "bonne", "super", "top", "promo", "garantie", "livraison", "main",
    "propre", "disponible", "dh", "mad", "dirham", "dirhams",
}

#: Synonymes et variantes orthographiques ramenes a une forme unique.
SYNONYMS: dict[str, str] = {
    "apple": "apple",
    "iphone": "iphone",
    "ipohne": "iphone",
    "ihpone": "iphone",
    "samsung": "samsung",
    "galaxy": "samsung",
    "playstation": "ps",
    "ps5": "ps5",
    "ps4": "ps4",
    "sony": "sony",
    "macbook": "macbook",
    "mac": "macbook",
    "nvidia": "nvidia",
    "geforce": "nvidia",
    "rtx": "rtx",
    "gtx": "gtx",
    "pc": "pc",
    "ordinateur": "pc",
    "laptop": "pc",
    "portable": "pc",
    "gamer": "gamer",
    "gaming": "gamer",
    "clim": "climatiseur",
    "climatisation": "climatiseur",
    "climatiseur": "climatiseur",
    "tele": "tv",
    "televiseur": "tv",
    "television": "tv",
    "tv": "tv",
    "lave": "machine",
    "laver": "machine",
    "machine": "machine",
    "go": "gb",
    "giga": "gb",
    "gigaoctet": "gb",
    "gb": "gb",
    "to": "tb",
    "tb": "tb",
    "pouce": "pouces",
    "pouces": "pouces",
    "inch": "pouces",
}

#: Marques reconnues, dans l'ordre de priorite de detection.
KNOWN_BRANDS: list[str] = [
    "apple", "samsung", "sony", "nvidia", "lg", "bosch", "xiaomi", "huawei",
    "dell", "hp", "lenovo", "asus", "acer", "msi", "toshiba", "whirlpool",
]

#: Categories deduites par mots-cles lorsque l'utilisateur n'en fournit pas.
CATEGORY_KEYWORDS: dict[str, tuple[str, ...]] = {
    "Telephonie": ("iphone", "samsung", "smartphone", "telephone", "xiaomi", "huawei"),
    "Informatique": ("pc", "macbook", "rtx", "gtx", "ordinateur", "carte", "graphique"),
    "Jeux video": ("ps5", "ps4", "playstation", "xbox", "nintendo", "console"),
    "Electromenager": ("climatiseur", "machine", "frigo", "refrigerateur", "four"),
    "Image et son": ("tv", "pouces", "barre", "son", "home", "cinema"),
}

_NON_ALNUM = re.compile(r"[^a-z0-9]+")
_SPLIT_ALPHA_DIGIT = re.compile(r"(?<=[a-z])(?=\d)|(?<=\d)(?=[a-z])")
_CAPACITY = re.compile(r"\b(\d+)\s*(gb|tb)\b")
_MODEL_NUMBER = re.compile(r"\b\d{2,5}\b")


def strip_accents(text: str) -> str:
    """Supprime les accents : 'Machine à laver' -> 'Machine a laver'."""
    decomposed = unicodedata.normalize("NFKD", text)
    return "".join(char for char in decomposed if not unicodedata.combining(char))


def normalize_text(text: str | None) -> str:
    """Minuscules, sans accents ni ponctuation, espaces compactes."""
    if not text:
        return ""
    lowered = strip_accents(str(text)).lower()
    # "iphone13" -> "iphone 13" pour rapprocher les variantes collees.
    spaced = _SPLIT_ALPHA_DIGIT.sub(" ", lowered)
    cleaned = _NON_ALNUM.sub(" ", spaced)
    return " ".join(cleaned.split())


def tokenize(text: str | None, keep_stopwords: bool = False) -> list[str]:
    """Decoupe un libelle en mots-cles normalises et dedoublonnes.

    Les groupes indissociables sont recolles : "128" + "gb" -> "128gb",
    "ps" + "5" -> "ps5". Sans cela, le chiffre isole d'un modele ferait
    correspondre des produits totalement differents.
    """
    normalized = normalize_text(text)
    if not normalized:
        return []
    words = [SYNONYMS.get(word, word) for word in normalized.split()]
    words = _merge_capacity_tokens(words)

    tokens: list[str] = []
    for token in words:
        if not keep_stopwords and token in STOPWORDS:
            continue
        if len(token) == 1 and not token.isdigit():
            continue
        if token not in tokens:
            tokens.append(token)
    return tokens


#: Marques deduites d'un mot-cle : "iphone" implique deja "apple".
IMPLIED_BRANDS: dict[str, str] = {
    "iphone": "apple",
    "macbook": "apple",
    "ipad": "apple",
    "ps5": "sony",
    "ps4": "sony",
    "rtx": "nvidia",
    "gtx": "nvidia",
}

#: Valeurs de stockage courantes, en gigaoctets.
CAPACITY_VALUES: set[str] = {"8", "16", "32", "64", "128", "256", "512", "1024"}


def _merge_capacity_tokens(tokens: list[str]) -> list[str]:
    """Fusionne "128" + "gb" en un seul token "128gb"."""
    merged: list[str] = []
    index = 0
    while index < len(tokens):
        token = tokens[index]
        following = tokens[index + 1] if index + 1 < len(tokens) else None
        if token.isdigit() and following in {"gb", "tb"}:
            merged.append(f"{token}{following}")
            index += 2
            continue
        # "ps" + "5" -> "ps5" (le decoupage lettre/chiffre les a separes).
        if token == "ps" and following is not None and following.isdigit():
            merged.append(f"{token}{following}")
            index += 2
            continue
        merged.append(token)
        index += 1
    return merged


def _drop_implied_brands(tokens: list[str]) -> list[str]:
    """Retire les marques redondantes avec un mot-cle deja present."""
    implied = {IMPLIED_BRANDS[token] for token in tokens if token in IMPLIED_BRANDS}
    if not implied:
        return tokens
    return [token for token in tokens if token not in implied or token in IMPLIED_BRANDS]


def _drop_capacity_tokens(tokens: list[str]) -> list[str]:
    """Retire la capacite de stockage de la signature produit.

    "iPhone 13", "iPhone 13 128GB" et "iPhone 13 256" designent le meme
    produit canonique ; la capacite reste disponible via `extract_capacity`
    et via `variant_signature` lorsqu'un regroupement plus fin est souhaite.
    """
    has_other_number = sum(
        1 for token in tokens if token.isdigit() and token not in CAPACITY_VALUES
    )
    result: list[str] = []
    for token in tokens:
        if token.endswith(("gb", "tb")) and token[:-2].isdigit():
            continue
        if token in {"gb", "tb"}:
            continue
        if token.isdigit() and token in CAPACITY_VALUES and has_other_number:
            continue
        result.append(token)
    return result


def normalized_name(text: str | None) -> str:
    """Signature canonique d'un produit, utilisee comme cle de regroupement.

    Les mots sont tries pour que l'ordre d'ecriture n'ait pas d'importance et
    les variantes equivalentes convergent vers la meme cle ::

        "iPhone 13"            -> "13 iphone"
        "iphone13"             -> "13 iphone"
        "Iphone 13 128"        -> "13 iphone"
        "Apple iPhone 13 128GB" -> "13 iphone"
    """
    tokens = tokenize(text)
    if not tokens:
        return ""
    tokens = _merge_capacity_tokens(tokens)
    tokens = _drop_implied_brands(tokens)
    tokens = _drop_capacity_tokens(tokens)
    if not tokens:
        tokens = tokenize(text)
    return " ".join(sorted(set(tokens)))


#: Mots-cles qui identifient reellement un produit (le reste est descriptif).
SIGNIFICANT_TOKENS: set[str] = set(KNOWN_BRANDS) | set(IMPLIED_BRANDS) | {
    "pc", "gamer", "tv", "climatiseur", "machine", "console", "btu",
    "pro", "max", "plus", "mini", "air", "ultra", "lite",
}


def _is_model_number(token: str) -> bool:
    """Un nombre identifie un modele s'il a au moins deux chiffres.

    Sont ecartes les chiffres isoles ("i5", "M2", "9kg") et les millesimes
    ("2023"), qui decrivent l'annonce sans distinguer le produit.
    """
    if not token.isdigit() or len(token) < 2:
        return False
    return not (1990 <= int(token) <= 2035)


def product_signature(text: str | None) -> str:
    """Signature large d'un produit, utilisee pour regrouper les annonces.

    Contrairement a `normalized_name`, seuls les mots reellement distinctifs
    sont conserves : marque, famille de produit et numero de modele. Les
    qualificatifs libres des vendeurs sont ignores, si bien que ::

        "PC Gamer RTX 4060 i5 16GB"
        "PC GAMER RTX 4060 32GB RAM"
        "pc gamer rtx4060 ryzen 5"

    partagent la meme signature "4060 gamer pc rtx", distincte de celle d'une
    carte graphique seule ("4060 rtx").
    """
    tokens = _drop_implied_brands(tokenize(text))
    kept: list[str] = []
    previous = ""
    for token in tokens:
        if token in SIGNIFICANT_TOKENS:
            kept.append(token)
        elif (
            _is_model_number(token)
            and previous in SIGNIFICANT_TOKENS
            and token not in CAPACITY_VALUES
        ):
            # Un nombre n'identifie un modele que s'il suit un mot-cle produit :
            # "iphone 13" oui, "batterie 89" non.
            kept.append(token)
        previous = token
    if not kept:
        # Produit hors catalogue connu : on retombe sur la signature fine.
        return normalized_name(text)
    return " ".join(sorted(set(kept)))


def variant_signature(text: str | None) -> str:
    """Signature fine incluant la capacite, pour distinguer 128GB et 256GB."""
    base = normalized_name(text)
    capacity = extract_capacity(text)
    return f"{base} {capacity}".strip() if capacity else base


def extract_brand(text: str | None) -> str | None:
    """Detecte une marque connue dans un libelle."""
    tokens = tokenize(text)
    for brand in KNOWN_BRANDS:
        if brand in tokens:
            return brand.capitalize()
    if "iphone" in tokens or "macbook" in tokens:
        return "Apple"
    if "ps5" in tokens or "ps4" in tokens:
        return "Sony"
    if "rtx" in tokens or "gtx" in tokens:
        return "Nvidia"
    return None


def extract_model(text: str | None) -> str | None:
    """Extrait un modele lisible : 'iphone 13', 'rtx 4060', 'ps5'..."""
    tokens = tokenize(text)
    if not tokens:
        return None
    anchors = ("iphone", "rtx", "gtx", "macbook", "ps5", "ps4", "tv", "climatiseur")
    for index, token in enumerate(tokens):
        if token in anchors:
            following = tokens[index + 1] if index + 1 < len(tokens) else ""
            if following and _MODEL_NUMBER.fullmatch(following):
                return f"{token} {following}".strip()
            return token
    number = next((token for token in tokens if _MODEL_NUMBER.fullmatch(token)), None)
    return f"{tokens[0]} {number}".strip() if number else tokens[0]


def extract_capacity(text: str | None) -> str | None:
    """Retourne la capacite de stockage normalisee, par exemple '128gb'."""
    match = _CAPACITY.search(normalize_text(text))
    if not match:
        return None
    return f"{match.group(1)}{match.group(2)}"


def guess_category(text: str | None) -> str | None:
    """Devine une categorie a partir des mots-cles du libelle."""
    tokens = set(tokenize(text))
    best: tuple[str, int] | None = None
    for category, keywords in CATEGORY_KEYWORDS.items():
        score = len(tokens.intersection(keywords))
        if score and (best is None or score > best[1]):
            best = (category, score)
    return best[0] if best else None


@dataclass(slots=True)
class NormalizedProduct:
    """Resultat complet de la normalisation d'un libelle."""

    name: str
    normalized_name: str
    brand: str | None
    model: str | None
    category: str | None
    capacity: str | None

    def as_dict(self) -> dict[str, str | None]:
        return {
            "name": self.name,
            "normalized_name": self.normalized_name,
            "brand": self.brand,
            "model": self.model,
            "category": self.category,
            "capacity": self.capacity,
        }


def normalize_product(title: str, category: str | None = None) -> NormalizedProduct:
    """Normalise un titre d'annonce en produit canonique."""
    clean_title = " ".join(str(title or "").split())[:255] or "Produit inconnu"
    return NormalizedProduct(
        name=clean_title,
        normalized_name=normalized_name(clean_title),
        brand=extract_brand(clean_title),
        model=extract_model(clean_title),
        category=category or guess_category(clean_title),
        capacity=extract_capacity(clean_title),
    )


def similarity(left: str | None, right: str | None) -> float:
    """Indice de Jaccard entre deux libelles, entre 0.0 et 1.0."""
    left_tokens = set(tokenize(left))
    right_tokens = set(tokenize(right))
    if not left_tokens or not right_tokens:
        return 0.0
    intersection = len(left_tokens & right_tokens)
    union = len(left_tokens | right_tokens)
    return intersection / union if union else 0.0


def matches_query(title: str | None, query: str | None, threshold: float = 0.6) -> bool:
    """Indique si une annonce correspond a la requete de l'utilisateur.

    La comparaison porte sur des ensembles de mots-cles normalises : elle est
    donc insensible a la casse, aux accents, a l'ordre des mots et aux
    variantes d'ecriture ("Clim" correspond a "Climatiseur").

    Une requete de un ou deux mots doit etre entierement retrouvee ; au-dela,
    une proportion `threshold` des mots-cles suffit.
    """
    query_tokens = tokenize(query)
    if not query_tokens:
        return True

    title_tokens = set(tokenize(title))
    if not title_tokens:
        return False

    matched = sum(1 for token in query_tokens if token in title_tokens)
    if len(query_tokens) <= 2:
        required = len(query_tokens)
    else:
        required = max(1, math.ceil(len(query_tokens) * threshold))
    return matched >= required


def deduplicate_key(source: str, external_id: str) -> str:
    """Cle unique d'une annonce : couple source + identifiant externe."""
    return f"{normalize_text(source)}::{str(external_id).strip().lower()}"
