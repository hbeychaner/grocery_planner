from fastapi import Depends, HTTPException, Request

from app.core.config import settings
from app.clients.base import BaseStoreClient
from app.clients.rohlik import RohlikStoreClient
from app.clients.kosik import KosikStoreClient
from app.clients.kupi import KupiClient
from app.services.alerts import AlertService
from app.services.auth import AuthService, AuthUser
from app.services.bls_client import BlsPriceIngestionService
from app.services.catalog import CatalogService
from app.services.catalog_update import CatalogUpdater
from app.services.classification_store import ClassificationService
from app.services.review import ReviewService
from app.services.comparator import PriceComparisonService
from app.services.csu_client import CsuPriceIngestionService
from app.services.monitoring import MonitoringService
from app.services.ollama import OllamaService
from app.services.price_history import PriceHistoryService
from app.services.product_search import ProductSearchService
from app.services.store_prices import StorePriceService
from app.services.tracker_runner import PriceTrackerRunner
from app.services.translation_cache import TranslationCacheService
from app.services.voice_formatter import VoiceResponseFormatter


# Singleton services for lifetime of app
_rohlik_client = RohlikStoreClient()
_kosik_client = KosikStoreClient()
_kupi_client = KupiClient()
_monitoring_service = MonitoringService()
_translation_cache = TranslationCacheService()
_voice_formatter = VoiceResponseFormatter()
_ollama_service = OllamaService(monitoring=_monitoring_service)
_catalog_service = CatalogService()
_store_price_service = StorePriceService(_catalog_service)
_product_search = ProductSearchService(_catalog_service)
_comparator_service = PriceComparisonService(
    search=_product_search,
    prices=_store_price_service,
    translations=_translation_cache,
    rohlik_client=_rohlik_client,
    kosik_client=_kosik_client,
    voice_formatter=_voice_formatter,
)
_price_history_service = PriceHistoryService()
_price_history_service.seed_from_yaml(settings.tracked_groceries_config_path)

# Czech names of the tracked groceries, for flyer searches and Czech answers
if settings.tracked_groceries_config_path.exists():
    import yaml as _yaml

    with open(settings.tracked_groceries_config_path, "r", encoding="utf-8") as _f:
        _tracked_raw = _yaml.safe_load(_f) or {}
    _tracked_dict = {
        e["query"]: [e["query_cs"]]
        for e in _tracked_raw.get("groceries", [])
        if e.get("query") and e.get("query_cs")
    }
    _translation_cache.seed_from_dictionary(_tracked_dict)

_tracker_runner = PriceTrackerRunner(
    search=_product_search,
    prices=_store_price_service,
    history=_price_history_service,
)
_csu_service = CsuPriceIngestionService(
    history=_price_history_service,
)
_bls_service = BlsPriceIngestionService(history=_price_history_service)
_auth_service = AuthService()
_review_service = ReviewService(ClassificationService(_catalog_service))
_catalog_updater = CatalogUpdater(_review_service.classifications)
_alert_service = AlertService()


def get_review_service() -> ReviewService:
    """Dependency provider for ReviewService."""
    return _review_service


def get_catalog_updater() -> CatalogUpdater:
    """Dependency provider for CatalogUpdater."""
    return _catalog_updater


def get_alert_service() -> AlertService:
    """Dependency provider for AlertService."""
    return _alert_service


def get_auth_service() -> AuthService:
    """Dependency provider for AuthService."""
    return _auth_service


def get_comparison_service() -> PriceComparisonService:
    """Dependency provider for PriceComparisonService."""
    return _comparator_service


def get_product_search() -> ProductSearchService:
    """Dependency provider for ProductSearchService."""
    return _product_search


def get_store_prices() -> StorePriceService:
    """Dependency provider for StorePriceService."""
    return _store_price_service


def get_ollama_service() -> OllamaService:
    """Dependency provider for OllamaService."""
    return _ollama_service


def get_monitoring_service() -> MonitoringService:
    """Dependency provider for MonitoringService."""
    return _monitoring_service


def get_translation_cache() -> TranslationCacheService:
    """Dependency provider for TranslationCacheService."""
    return _translation_cache


def get_rohlik_client() -> BaseStoreClient:
    """Dependency provider for Rohlik client."""
    return _rohlik_client


def get_kosik_client() -> BaseStoreClient:
    """Dependency provider for Kosik client."""
    return _kosik_client


def get_price_history_service() -> PriceHistoryService:
    """Dependency provider for PriceHistoryService."""
    return _price_history_service


def get_tracker_runner() -> PriceTrackerRunner:
    """Dependency provider for PriceTrackerRunner."""
    return _tracker_runner


def get_kupi_client() -> KupiClient:
    """Dependency provider for KupiClient."""
    return _kupi_client


def get_csu_service() -> CsuPriceIngestionService:
    """Dependency provider for CsuPriceIngestionService."""
    return _csu_service


def get_bls_service() -> BlsPriceIngestionService:
    """Dependency provider for BlsPriceIngestionService."""
    return _bls_service


SESSION_COOKIE_NAME = "gp_session"


def require_admin(request: Request, auth: AuthService = Depends(get_auth_service)) -> AuthUser:
    """Dependency: require a signed-in session user with the admin role."""
    user = auth.get_user_by_session(request.cookies.get(SESSION_COOKIE_NAME))
    if user is None:
        raise HTTPException(status_code=401, detail="Authentication required")
    if user.role != "admin":
        raise HTTPException(status_code=403, detail="Admin role required")
    return user
