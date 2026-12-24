import asyncio
import logging
import time
from datetime import datetime, timedelta, timezone
from typing import List, Optional
from pydantic import BaseModel, Field

from app.models.enums import StoreType
from app.services.price_history import PriceHistoryService
from app.services.product_search import ProductSearchService
from app.services.store_prices import StorePriceService

logger = logging.getLogger(__name__)

# A sweep reuses prices at most this old instead of fetching them again
MAX_PRICE_AGE = timedelta(hours=1)


class TrackerRunResult(BaseModel):
    """Summary of a batch price-tracking sweep."""

    total_items: int
    succeeded: int
    failed: int
    snapshots_recorded: int
    unknown_items: List[str] = Field(default_factory=list, description="Tracked items that name no known product type")
    stale_stores: List[str] = Field(default_factory=list, description="Stores left out because their prices are not current")
    duration_seconds: float
    started_at: str
    finished_at: str


class PriceTrackerRunner:
    """Refreshes store prices, then records the best price of every tracked grocery item."""

    def __init__(self, search: ProductSearchService, prices: StorePriceService, history: PriceHistoryService) -> None:
        self.search = search
        self.prices = prices
        self.history = history
        self._run_lock = asyncio.Lock()

    async def run(self, limit: Optional[int] = None) -> TrackerRunResult:
        """Record current unit prices for active tracked items."""
        async with self._run_lock:
            return await asyncio.to_thread(self._run, limit)

    def _run(self, limit: Optional[int] = None) -> TrackerRunResult:
        started = datetime.now(timezone.utc)
        t0 = time.monotonic()
        self.prices.refresh(max_age=MAX_PRICE_AGE)

        # Never record yesterday's price as today's
        stamps = self.prices.fetched_at()
        stale = [s.value for s in StoreType if s.value not in stamps or stamps[s.value] < started - MAX_PRICE_AGE]
        if stale:
            logger.error("Prices of %s are not current; they are left out of this sweep", ", ".join(stale))

        items = self.history.list_tracked_items(active_only=True)
        if limit is not None and limit > 0:
            items = items[:limit]
        succeeded = failed = recorded = 0
        unknown: List[str] = []
        for item in items:
            try:
                found = self.search.search(item.query)
                if found.type is None:
                    unknown.append(item.query)
                found.products = [p for p in found.products if p.store.value not in stale]
                found.any_form = [p for p in found.any_form if p.store.value not in stale]
                recorded += self.history.record_prices(item.query, found, recorded_at=started)
                succeeded += 1
            except Exception as exc:
                failed += 1
                logger.warning(f"Price check failed for '{item.query}': {exc}")
        if unknown:
            logger.warning("Tracked items with no known product type, so no price recorded: %s", ", ".join(unknown))

        return TrackerRunResult(
            total_items=len(items),
            succeeded=succeeded,
            failed=failed,
            snapshots_recorded=recorded,
            unknown_items=unknown,
            stale_stores=stale,
            duration_seconds=round(time.monotonic() - t0, 2),
            started_at=started.isoformat(),
            finished_at=datetime.now(timezone.utc).isoformat(),
        )
