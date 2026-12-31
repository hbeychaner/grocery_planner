import asyncio
from typing import Dict, List, Optional
from fastapi import APIRouter, BackgroundTasks, Depends, Query
from pydantic import BaseModel, Field

from app.api.deps import get_price_history_service, get_product_search, get_store_prices
from app.clients.base import normalize_detergent_wash_unit
from app.models.enums import StoreType
from app.models.product import ProductSale, StoreProduct
from app.services.price_history import PriceHistoryService
from app.services.product_search import ProductSearchService
from app.services.product_typing import resolve_query
from app.services.store_prices import StorePriceService
from app.services.tracker_runner import MAX_PRICE_AGE

router = APIRouter()


class DiscountedProductItem(BaseModel):
    """A discounted store product with its active sales and expiration metadata."""

    query: str = Field(..., description="Watchlist item or search query that matched this product")
    category: Optional[str] = Field(default=None, description="Tracked grocery category if applicable")
    product: StoreProduct = Field(..., description="Normalized product with current effective price")
    best_sale: Optional[ProductSale] = Field(default=None, description="Highest-discount active sale matching filters")
    all_sales: List[ProductSale] = Field(default_factory=list, description="All active discounts on this product")


class DiscountTrackerResponse(BaseModel):
    """Response payload for the Discount Tracker."""

    known_type: bool = Field(..., description="False when the query names no known product type, so nothing was searched")
    total_discounts: int = Field(..., ge=0, description="Discounts found, before the list was cut to the limit")
    fetched_at: Optional[str] = Field(..., description="UTC ISO timestamp of the prices; None if none are stored yet")
    refreshing: bool = Field(default=False, description="Whether new prices are being fetched now")
    items: List[DiscountedProductItem] = Field(default_factory=list)


def _pick_best_sale(
    product: StoreProduct,
    include_expiration: bool,
) -> tuple[Optional[ProductSale], List[ProductSale]]:
    """Return (best_sale, filtered_sales) for a product respecting include_expiration."""
    filtered = [
        s
        for s in product.sales
        if include_expiration or s.sale_type.lower() != "expiration"
    ]
    if not filtered and product.is_on_sale:
        filtered = [
            ProductSale(
                sale_type=product.sale_type or "sale",
                price=product.price,
                original_price=product.original_price,
                unit_price=product.unit_price,
                discount_percentage=product.discount_percentage,
                ends_at=product.sale_ends_at,
            )
        ]
    if not filtered:
        return None, []
    best = max(
        filtered,
        key=lambda s: (s.discount_percentage or 0, -float(s.price)),
    )
    return best, filtered


@router.get("", response_model=DiscountTrackerResponse)
async def get_active_discounts(
    background: BackgroundTasks,
    q: Optional[str] = Query(default=None, description="Product type to list discounts for; default is the whole watchlist"),
    store: Optional[StoreType] = Query(default=None, description="Optional store filter ('rohlik' or 'kosik')"),
    include_expiration: bool = Query(default=True, description="Include near-expiration clearance discounts"),
    limit: int = Query(default=25, ge=1, le=5000, description="Maximum number of discounts to return, largest first"),
    refresh: bool = Query(
        default=False,
        description="Also fetch new prices in the background if they are over an hour old. This takes a few minutes",
    ),
    search: ProductSearchService = Depends(get_product_search),
    prices: StorePriceService = Depends(get_store_prices),
    history: PriceHistoryService = Depends(get_price_history_service),
) -> DiscountTrackerResponse:
    """Return discounts on products known to be on the watchlist or of the requested type."""
    refreshing = prices.refreshing
    if refresh and not refreshing and prices.is_older_than(MAX_PRICE_AGE):
        background.add_task(prices.refresh, max_age=MAX_PRICE_AGE)
        refreshing = True

    query = (q or "").strip()
    category: Dict[str, Optional[str]] = {}
    if not query:
        category = {item.query: item.category for item in history.list_tracked_items(active_only=True)}
    found = await asyncio.to_thread(search.on_sale, [query] if query else list(category))

    items: List[DiscountedProductItem] = []
    for item, product in found:
        if store is not None and product.store != store:
            continue
        best_sale, sales = _pick_best_sale(product, include_expiration=include_expiration)
        if best_sale:
            fixed_unit = normalize_detergent_wash_unit(
                name=product.name,
                price=best_sale.price,
                unit_type=product.unit_type,
                unit_price=best_sale.unit_price or product.unit_price,
            )
            if fixed_unit != product.unit_type:
                product = product.model_copy(update={"unit_type": fixed_unit})
            items.append(
                DiscountedProductItem(
                    query=item, category=category.get(item), product=product, best_sale=best_sale, all_sales=sales
                )
            )
    items.sort(
        key=lambda i: (
            -((i.best_sale.discount_percentage or 0) if i.best_sale else 0),
            (i.best_sale.ends_at if i.best_sale else None) or "9999-12-31",
            float(i.product.price),
        )
    )
    stamps = prices.fetched_at()
    return DiscountTrackerResponse(
        known_type=not query or resolve_query(query).type is not None,
        total_discounts=len(items),
        fetched_at=min(stamps.values()).isoformat() if stamps else None,
        refreshing=refreshing,
        items=items[:limit],
    )
