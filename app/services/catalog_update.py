"""Weekly import of the stores' new products.

Runs just before a daily price refresh, so a new product has a type and a price the same
day. The outcome of each store's last attempt is kept on disk for the review page.
"""

import logging
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Dict, List, Optional, Sequence

import yaml
from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.catalog_ingest import DETAIL_MAX_AGE, IMPORTERS, StoreImport, make_client
from app.services.classification_store import ClassificationService

logger = logging.getLogger(__name__)

CATEGORIES_PATH = settings.base_dir / "config" / "catalog_categories.yaml"
STATUS_PATH = settings.base_dir / "data" / "catalog_import_status.json"
# Half a day under a week, so that the import does not slip a day later each time
IMPORT_INTERVAL = timedelta(days=6, hours=12)
# Keeps an unattended run short and within the server's memory. The rest waits a day.
MAX_DETAILS = 2000


class StoreStatus(BaseModel):
    """One store's last import attempt, and when one last succeeded."""

    attempted_at: Optional[datetime] = None
    succeeded_at: Optional[datetime] = None
    ok: Optional[bool] = None
    error: str = ""
    # Counts of the last successful import
    listed: int = 0
    added: int = 0
    changed: int = 0
    waiting: int = 0
    not_listed: int = 0
    failed_categories: List[str] = Field(default_factory=list)


class ImportStatus(BaseModel):
    stores: Dict[str, StoreStatus] = Field(default_factory=dict)


class CatalogUpdater:
    """Imports and classifies new products, one store after the other."""

    def __init__(
        self,
        classifications: ClassificationService,
        status_path: Path = STATUS_PATH,
        categories_path: Path = CATEGORIES_PATH,
    ) -> None:
        self.classifications = classifications
        self.catalog = classifications.catalog
        self.status_path = status_path
        self.categories_path = categories_path
        self._lock = threading.Lock()

    def status(self) -> ImportStatus:
        if not self.status_path.exists():
            return ImportStatus()
        return ImportStatus.model_validate_json(self.status_path.read_text(encoding="utf-8"))

    def due(self, now: Optional[datetime] = None) -> List[str]:
        """Stores whose last import is a week old, failed, or left new products waiting."""
        now = now or datetime.now(timezone.utc)
        stores = self.status().stores
        return [
            store
            for store in sorted(IMPORTERS)
            if (last := stores.get(store)) is None
            or not last.ok
            or last.waiting
            or last.succeeded_at is None
            or now - last.succeeded_at >= IMPORT_INTERVAL
        ]

    def update(
        self,
        stores: Optional[Sequence[str]] = None,
        limit: Optional[int] = MAX_DETAILS,
        max_age: timedelta = DETAIL_MAX_AGE,
    ) -> Dict[str, StoreImport]:
        """Import ``stores`` (default: those due). A store that fails keeps its catalog as it was."""
        with self._lock:
            chosen = self.due() if stores is None else list(stores)
            if not chosen:
                return {}
            config = yaml.safe_load(self.categories_path.read_text(encoding="utf-8"))
            status = self.status()
            imports: Dict[str, StoreImport] = {}
            for store in chosen:
                last = status.stores.setdefault(store, StoreStatus())
                last.attempted_at = datetime.now(timezone.utc)
                try:
                    with make_client() as client:
                        imports[store] = IMPORTERS[store](client).run(config[store], self.catalog, limit, max_age)
                except Exception as exc:  # recorded and shown, never swallowed
                    logger.error("%s: import failed, catalog unchanged: %s", store, exc)
                    last.ok, last.error = False, str(exc)
            if imports:
                self._classify(imports, status)
            self.status_path.parent.mkdir(parents=True, exist_ok=True)
            self.status_path.write_text(status.model_dump_json(), encoding="utf-8")
            return imports

    def _classify(self, imports: Dict[str, StoreImport], status: ImportStatus) -> None:
        """Classify what was imported. An import counts as done only once its products have a type."""
        try:
            changes = self.classifications.apply_rules()
        except Exception as exc:
            logger.error("Imported products could not be classified: %s", exc)
            for store in imports:
                status.stores[store].ok = False
                status.stores[store].error = f"imported, but not classified: {exc}"
            return
        logger.info("Catalog import: %d products new or changed type", len(changes))
        for store, result in imports.items():
            for failure in result.failed_categories:
                logger.warning("%s: category skipped: %s", store, failure)
            last = status.stores[store]
            status.stores[store] = StoreStatus(
                attempted_at=last.attempted_at,
                succeeded_at=last.attempted_at,
                ok=True,
                listed=result.listed,
                added=result.saved.added,
                changed=result.saved.changed,
                waiting=result.waiting,
                not_listed=result.not_listed,
                failed_categories=result.failed_categories,
            )
