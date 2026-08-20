"""Application FastAPI du Market Intelligence Engine.

Au demarrage : creation du fichier SQLite et des tables, insertion des donnees
de reference (villes, categories), montage des fichiers statiques et des
gabarits Jinja2.

L'absence de `GOOGLE_API_KEY` n'empeche jamais le demarrage : l'application
fonctionne alors en mode statistique seul.
"""

from __future__ import annotations

from contextlib import asynccontextmanager
from typing import Any

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.responses import HTMLResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import __version__
from app.api import analysis as analysis_routes
from app.api import products as product_routes
from app.api import search as search_routes
from app.api.schemas import HealthResponse
from app.collectors.registry import available_collectors
from app.config import settings
from app.database.connection import init_db, session_scope
from app.logging_config import get_logger, setup_logging
from app.services.product_service import count_listings, ensure_reference_data

setup_logging()
logger = get_logger(__name__)

STATIC_DIR = settings.base_dir / "app" / "static"
TEMPLATES_DIR = settings.base_dir / "app" / "templates"


@asynccontextmanager
async def lifespan(application: FastAPI):
    """Initialise la base au demarrage et journalise l'etat de l'IA."""
    init_db()
    with session_scope() as db:
        ensure_reference_data(db)

    if settings.ai_enabled:
        logger.info("Analyse IA activee (modele %s).", settings.gemini_model)
    else:
        # On indique l'absence de cle sans jamais afficher de valeur.
        logger.warning(
            "GOOGLE_API_KEY absente : l'application demarre en mode statistique seul "
            "(AI Analysis unavailable)."
        )
    logger.info("Collectors actifs : %s", ", ".join(settings.enabled_collectors) or "aucun")
    yield
    logger.info("Arret de l'application.")


def create_app() -> FastAPI:
    """Construit et configure l'application FastAPI."""
    application = FastAPI(
        title="Market Intelligence Engine",
        description=(
            "Moteur de recherche et d'analyse de marche pour produits d'occasion. "
            "Collecte multi-sources, statistiques en Python, analyse IA facultative."
        ),
        version=__version__,
        lifespan=lifespan,
    )

    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    templates = Jinja2Templates(directory=str(TEMPLATES_DIR))
    # Jinja2 echappe le HTML par defaut : protection contre les injections XSS
    # dans les titres d'annonces et les noms de vendeurs issus des sources.
    templates.env.autoescape = True
    templates.env.globals.update(
        app_name="Market Intelligence Engine",
        app_version=__version__,
        currency=settings.default_currency,
        country=settings.default_country,
        ai_enabled=settings.ai_enabled,
    )
    templates.env.filters["money"] = _format_money
    application.state.templates = templates

    application.include_router(search_routes.router)
    application.include_router(product_routes.router)
    application.include_router(analysis_routes.router)

    _register_root_routes(application)
    _register_error_handlers(application)
    return application


def _format_money(value: Any, currency: str | None = None) -> str:
    """Filtre Jinja2 : formate un montant, par exemple `3 420 DH`."""
    if value is None:
        return "-"
    try:
        amount = float(value)
    except (TypeError, ValueError):
        return "-"
    unit = currency or ("DH" if settings.default_currency == "MAD" else settings.default_currency)
    return f"{amount:,.0f} {unit}".replace(",", " ")


def _register_root_routes(application: FastAPI) -> None:
    """Page d'accueil, sante et description des collectors."""

    @application.get("/", response_class=HTMLResponse, include_in_schema=False)
    def home(request: Request) -> HTMLResponse:
        from app.services.product_service import list_categories, list_locations

        with session_scope() as db:
            context = {
                "request": request,
                "cities": [location.name for location in list_locations(db)],
                "categories": [category.name for category in list_categories(db)],
                "radius_choices": search_routes.RADIUS_CHOICES,
                "condition_choices": search_routes.CONDITION_CHOICES,
                "default_city": settings.default_city,
                "default_radius": settings.default_radius_km,
                "currency": settings.default_currency,
                "ai_enabled": settings.ai_enabled,
                "collectors": available_collectors(),
                "total_listings": count_listings(db),
                "error": None,
            }
        return application.state.templates.TemplateResponse(request, "index.html", context)

    @application.get("/api/health", response_model=HealthResponse, tags=["api"])
    def health() -> HealthResponse:
        """Etat de l'application (la cle API n'est jamais exposee)."""
        with session_scope() as db:
            total = count_listings(db)
        return HealthResponse(
            status="ok",
            version=__version__,
            database=settings.sqlite_path.name,
            listings=total,
            ai_enabled=settings.ai_enabled,
            collectors=available_collectors(),
        )

    @application.get("/api/collectors", tags=["api"])
    def collectors() -> dict[str, Any]:
        """Sources disponibles et sources actives."""
        return {
            "enabled": settings.enabled_collectors,
            "available": available_collectors(),
        }


def _register_error_handlers(application: FastAPI) -> None:
    """Pages d'erreur HTML pour l'interface, JSON pour l'API."""

    def _wants_json(request: Request) -> bool:
        return request.url.path.startswith("/api") or "application/json" in request.headers.get(
            "accept", ""
        )

    @application.exception_handler(StarletteHTTPException)
    async def http_exception_handler(request: Request, exc: StarletteHTTPException):
        if _wants_json(request):
            return JSONResponse(status_code=exc.status_code, content={"detail": exc.detail})
        return application.state.templates.TemplateResponse(
            request,
            "error.html",
            {"status_code": exc.status_code, "detail": exc.detail},
            status_code=exc.status_code,
        )

    def _clean_errors(exc: RequestValidationError) -> list[dict[str, Any]]:
        """Ne conserve que les champs serialisables d'une erreur de validation.

        Le contexte brut de Pydantic peut contenir une exception Python, qui
        n'est pas convertible en JSON.
        """
        cleaned: list[dict[str, Any]] = []
        for error in exc.errors():
            cleaned.append(
                {
                    "type": error.get("type"),
                    "loc": [str(part) for part in error.get("loc", ())],
                    "msg": str(error.get("msg", "")),
                }
            )
        return cleaned

    @application.exception_handler(RequestValidationError)
    async def validation_exception_handler(request: Request, exc: RequestValidationError):
        logger.warning("Requete invalide sur %s", request.url.path)
        if _wants_json(request):
            return JSONResponse(status_code=422, content={"detail": _clean_errors(exc)})
        return application.state.templates.TemplateResponse(
            request,
            "error.html",
            {
                "status_code": 422,
                "detail": "Parametres de recherche invalides.",
            },
            status_code=422,
        )


app = create_app()
