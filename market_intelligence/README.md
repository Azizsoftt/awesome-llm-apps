# Market Intelligence Engine

Moteur de recherche et d'analyse de marche pour produits d'occasion, concu pour
le Maroc (devise **MAD / DH**, villes principales : Casablanca, Rabat, Marrakech,
Tanger, Fes, Agadir).

L'application collecte des annonces, les nettoie, les dedoublonne, calcule des
statistiques de prix, evalue la concurrence, detecte les meilleures affaires,
estime la rentabilite, puis - **optionnellement** - fait interpreter ces
resultats par Google Gemini.

> Sans cle `GOOGLE_API_KEY`, l'application fonctionne normalement : seuls les
> commentaires qualitatifs sont remplaces par la mention `AI Analysis unavailable`.

---

## 1. Fonctionnalites

| Domaine | Contenu |
|---|---|
| Recherche | Produit, categorie, ville, rayon, fourchette de prix, etat ; insensible a la casse et aux accents |
| Normalisation | `iPhone 13`, `iphone13`, `Iphone 13 128`, `Apple iPhone 13 128GB` sont regroupes sur un meme produit |
| Collecte | Architecture par `Collector` interchangeable (`demo` fourni, `facebook` en point d'extension) |
| Statistiques | Total, vendeurs uniques, min, max, moyenne, mediane, ecart-type, quartiles, distribution, fourchette la plus frequente |
| Meilleures affaires | Remise par rapport au prix de marche et `Opportunity Score` de 0 a 100 |
| Concurrence | Score 0-100 et niveau `LOW` / `MEDIUM` / `HIGH` |
| Rentabilite | Cout total, prix de revente attendu, benefice brut, marge, ROI |
| Tableau de bord | Chart.js : distribution, prix par ville, evolution des prix, radar de concurrence |
| Carte | Leaflet + OpenStreetMap, marqueurs colores selon le score d'opportunite |
| IA | Google Gemini, reponse JSON structuree, mise en cache, jamais bloquante |

---

## 2. Installation

Python **3.11 ou superieur** est requis.

```bash
python -m venv venv
```

Linux / macOS :

```bash
source venv/bin/activate
```

Windows :

```bash
venv\Scripts\activate
```

Puis :

```bash
pip install -r requirements.txt
cp .env.example .env      # Windows : copy .env.example .env
python run.py
```

L'application est disponible sur **http://127.0.0.1:8000**
La documentation interactive de l'API est sur **http://127.0.0.1:8000/docs**

Au premier lancement, `data/market_intelligence.db` est cree automatiquement
avec l'ensemble des tables, des index et des villes de reference.

---

## 3. Configuration

Toute la configuration passe par le fichier `.env` (jamais versionne) :

```env
GOOGLE_API_KEY=            # facultatif ; vide = mode statistique seul
GEMINI_MODEL=gemini-2.0-flash
APP_HOST=127.0.0.1
APP_PORT=8000
DATABASE_URL=sqlite:///data/market_intelligence.db
LOG_LEVEL=INFO
DEFAULT_CURRENCY=MAD
DEFAULT_COUNTRY=Morocco
DEFAULT_CITY=Casablanca
DEFAULT_RADIUS_KM=10
ENABLED_COLLECTORS=demo    # liste separee par des virgules : demo, facebook
AI_CACHE_TTL_HOURS=24
```

La cle API n'est **jamais** ecrite dans le code, ni stockee en base, ni affichee
dans l'interface, ni journalisee : un filtre de securite masque automatiquement
tout secret avant ecriture dans `logs/`.

---

## 4. Structure du projet

```text
market_intelligence/
├── app/
│   ├── main.py                 # application FastAPI, gabarits, gestion d'erreurs
│   ├── config.py               # configuration issue de l'environnement
│   ├── logging_config.py       # journalisation + masquage des secrets
│   ├── database/
│   │   ├── connection.py       # moteur SQLite, sessions, creation du schema
│   │   └── models.py           # 8 tables ORM et leurs index
│   ├── api/
│   │   ├── schemas.py          # validation Pydantic des entrees et sorties
│   │   ├── search.py           # recherche, meilleures affaires, carte
│   │   ├── products.py         # annonces et produits
│   │   └── analysis.py         # tableau de bord, rentabilite, IA
│   ├── collectors/
│   │   ├── base.py             # interface BaseCollector
│   │   ├── demo.py             # jeu de donnees local (>150 annonces)
│   │   ├── facebook.py         # point d'extension respectueux des CGU
│   │   └── registry.py         # selection des collectors actifs
│   ├── analysis/
│   │   ├── pricing.py          # statistiques de prix, distribution, groupes
│   │   ├── competition.py      # score et niveau de concurrence
│   │   ├── profitability.py    # cout total, marge, ROI
│   │   └── scoring.py          # remise et Opportunity Score
│   ├── ai/
│   │   ├── gemini.py           # client HTTP Gemini, tolerant aux pannes
│   │   └── prompts.py          # construction du prompt et reponse de repli
│   ├── services/
│   │   ├── normalization.py    # normalisation et correspondance des libelles
│   │   ├── product_service.py  # persistance, deduplication, historique
│   │   └── search_service.py   # orchestration complete + cache IA
│   ├── templates/              # gabarits Jinja2 (interface en francais)
│   └── static/                 # style.css et app.js
├── data/market_intelligence.db # base creee au premier lancement
├── logs/                       # app.log, errors.log, collector.log, ai.log
├── tests/                      # 67 tests
├── requirements.txt
└── run.py
```

---

## 5. Flux de traitement

```text
Collectors
   ↓
Base de donnees (deduplication source + external_id)
   ↓
Nettoyage
   ↓
Analyse statistique Python
   ↓
Meilleures affaires
   ↓
Gemini (resume compact uniquement, avec cache)
```

Gemini ne recoit **jamais** de HTML ni la totalite des annonces : uniquement un
resume d'une vingtaine de lignes. Les montants financiers affiches proviennent
toujours des calculs Python ; l'IA sert a interpreter, pas a calculer.

---

## 6. Points de calcul

**Prix de marche** : mediane des prix apres suppression des valeurs aberrantes
(methode de l'ecart interquartile), calculee separement par produit lorsque la
recherche en melange plusieurs.

**Remise :**

```text
discount_percentage = (market_price - listing_price) / market_price * 100
```

**Opportunity Score** (0-100) : remise, ajustee selon l'etat du bien, le type de
vendeur et la fraicheur de l'annonce.

| Score | Mention |
|---|---|
| 90-100 | Excellent |
| 75-89 | Very Good |
| 60-74 | Good |
| 40-59 | Weak |
| 0-39 | Poor |

**Concurrence** : moyenne ponderee du volume d'annonces (35 %), du nombre de
vendeurs (25 %), de la repetition des produits (20 %) et de l'alignement des
prix (20 %). En dessous de 40 : `LOW`, jusqu'a 70 : `MEDIUM`, au-dela : `HIGH`.

**Rentabilite :**

```text
Cout total  = achat + transport + reparation + autres
Benefice    = prix de revente attendu - cout total
Marge       = benefice / prix de revente * 100
ROI         = benefice / cout total * 100
```

Exemple : achat 2 500 + transport 100 + reparation 100 + divers 50 = **2 750 DH**,
revente 3 400 DH, benefice **650 DH**, ROI **23,64 %**.

---

## 7. API

| Methode | Route | Description |
|---|---|---|
| GET | `/` | Page de recherche |
| GET | `/search` | Resultats (HTML) |
| POST | `/api/search` | Recherche complete (JSON) |
| GET | `/api/search` | Variante GET de la recherche |
| GET | `/listings` · `/api/listings` | Annonces collectees |
| GET | `/listing/{id}` · `/api/listing/{id}` | Detail d'une annonce et historique de prix |
| GET | `/product/{id}` · `/api/product/{id}` | Fiche produit |
| GET | `/analysis/{id}` · `/api/analysis/{id}` | Tableau de bord d'une analyse |
| POST | `/api/analysis/ai` | Analyse IA (avec cache) |
| GET | `/best-deals` · `/api/best-deals` | Meilleures opportunites |
| GET | `/map` · `/api/map` | Carte des annonces |
| POST | `/api/profitability` | Simulateur de rentabilite |
| GET | `/api/health` · `/api/collectors` · `/api/searches` | Etat, sources, historique |

Exemple :

```bash
curl -X POST http://127.0.0.1:8000/api/search \
  -H "Content-Type: application/json" \
  -d '{"query": "iPhone 13", "location": "Casablanca", "radius_km": 50}'
```

### Schema de la reponse IA

```json
{
  "market_summary": "",
  "competition": { "level": "LOW|MEDIUM|HIGH", "score": 0 },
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
  "advice": []
}
```

---

## 8. Ajouter une source (Avito, Jumia, autre)

Aucune modification de la base ni de l'interface n'est necessaire.

1. Creer `app/collectors/avito.py` :

```python
from app.collectors.base import BaseCollector, RawListing


class AvitoCollector(BaseCollector):
    name = "avito"
    label = "Avito"

    def search(self, query, location=None, radius_km=None, **kwargs):
        listings = []
        # ... collecte, puis pour chaque annonce :
        # listings.append(RawListing(source=self.name, external_id=..., title=...,
        #                            price=..., location=...))
        return listings
```

2. L'enregistrer dans `app/collectors/registry.py` :

```python
COLLECTOR_CLASSES = {
    DemoCollector.name: DemoCollector,
    FacebookCollector.name: FacebookCollector,
    AvitoCollector.name: AvitoCollector,
}
```

3. L'activer dans `.env` :

```env
ENABLED_COLLECTORS=demo,avito
```

Une source en echec est journalisee puis ignoree : elle n'interrompt jamais une
recherche.

---

## 9. Collecte responsable

Le collector Facebook fourni est un **point d'extension**, inactif par defaut.
Lorsqu'il est configure (variable `FACEBOOK_FEED_URL` pointant vers une source
publique autorisee), il :

* verifie le `robots.txt` avant toute requete ;
* respecte un delai minimal de 2 secondes entre deux appels ;
* s'arrete si la source signale une limitation de debit ;
* ne contourne aucune protection, aucun CAPTCHA et aucune limitation technique ;
* n'utilise ni compte utilisateur, ni cookie, ni session authentifiee.

Utilisez uniquement des sources dont l'acces vous est permis par leurs
conditions d'utilisation ou par une autorisation explicite.

---

## 10. Securite

* Configuration et secrets par variables d'environnement ;
* validation stricte des entrees avec Pydantic (types, bornes, longueurs) ;
* acces aux donnees exclusivement via l'ORM SQLAlchemy avec parametres lies,
  donc pas d'injection SQL possible ;
* echappement automatique des gabarits Jinja2 et echappement explicite cote
  JavaScript, contre les injections XSS ;
* aucun mot de passe, cookie ou identifiant d'utilisateur stocke ;
* aucune cle API en base de donnees ni dans les journaux.

L'application ne comporte pas de session utilisateur : les formulaires sont en
lecture seule (`GET`) et n'exposent donc pas de surface CSRF. Si une
authentification est ajoutee, activer un jeton CSRF sur les formulaires `POST`.

---

## 11. Tests

```bash
python -m pytest tests -q
```

67 tests couvrent la normalisation, les collectors, les calculs statistiques et
financiers, les routes HTTP, la validation des entrees et le comportement de
l'IA avec et sans cle API.

---

## 12. Feuille de route

* Collectors Avito et Jumia ;
* interface multilingue (arabe et anglais en complement du francais) ;
* alertes sur baisse de prix ;
* export CSV et Excel des analyses.
