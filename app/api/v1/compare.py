import asyncio
from datetime import datetime
from decimal import Decimal
from itertools import zip_longest
from typing import Dict, List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import get_comparison_service, get_kupi_client, get_review_service
from app.clients.kupi import KupiClient, KupiDeal
from app.models.comparison import (
    BasketComparisonRequest,
    BasketComparisonResponse,
    ComparisonResponse,
)
from app.models.enums import StoreType, UnitType
from app.models.product import Facet, FoundProduct
from app.services.comparator import DEFAULT_LIMIT, PriceComparisonService
from app.services.names import label_name, type_name
from app.services.openfoodfacts import OpenFoodFactsImageService, get_off_image_service
from app.services.product_search import base_unit
from app.services.review import ReviewService
from app.services.suggestions import Suggestion, all_suggestions, kinds, related

router = APIRouter()

_INTERNAL_LABEL_PREFIXES = ("also:", "contains:")
_ONLINE_STORE_TOKENS = ("rohlik", "rohlík", "kosik", "košík")


class ListedProduct(BaseModel):
    """One row of the search page."""

    store: StoreType
    product_id: str
    name: str
    brand: Optional[str] = None
    price: Decimal
    original_price: Optional[Decimal] = None
    is_on_sale: bool = False
    discount_percentage: Optional[int] = None
    sale_type: Optional[str] = None
    unit: UnitType = Field(..., description="What unit_price is per: kg, l or a piece")
    unit_price: Optional[Decimal] = None
    pack: Optional[Decimal] = Field(default=None, description="Pack size in that unit")
    labels: List[str] = Field(default_factory=list)
    image_url: Optional[str] = None
    url: Optional[str] = None
    section: Optional[str] = None
    secondary: bool = False

    @classmethod
    def of(cls, product: FoundProduct, off_image_url: Optional[str] = None) -> "ListedProduct":
        pack = round(product.price / product.unit_price, 3) if product.unit_price else None
        public_labels = [lb for lb in product.labels if not lb.startswith(_INTERNAL_LABEL_PREFIXES)]
        shown = product.model_dump(include=set(cls.model_fields) - {"unit", "pack", "labels", "image_url"})
        return cls(**shown, unit=base_unit(product), pack=pack, labels=public_labels, image_url=off_image_url)


class ListedKupiDeal(BaseModel):
    """Promotional deal from a Czech brick-and-mortar store via Kupi.cz."""

    store: str
    product_name: str
    price: Decimal
    unit: UnitType = UnitType.UNKNOWN
    unit_price: Optional[Decimal] = None
    pack: Optional[Decimal] = None
    url: str

    @classmethod
    def of(cls, deal: KupiDeal) -> "ListedKupiDeal":
        pack = round(deal.price / deal.unit_price, 3) if deal.unit_price and deal.unit_price > 0 else None
        return cls(
            store=deal.store,
            product_name=deal.product_name,
            price=deal.price,
            unit=deal.unit_type,
            unit_price=deal.unit_price,
            pack=pack,
            url=deal.url,
        )


class ProductList(BaseModel):
    """Both stores' products in one list, best value first."""

    query: str
    verified: bool = Field(..., description="False when the products are only the stores' own text matches")
    filters: List[str] = Field(default_factory=list)
    facets: List[Facet] = Field(default_factory=list)
    label_names: Dict[str, Dict[str, str]] = Field(default_factory=dict)
    kinds: List[Suggestion] = Field(default_factory=list, description="Narrower searches, for a broad one like cheese")
    related: List[Suggestion] = Field(default_factory=list)
    total: int
    products: List[ListedProduct]
    kupi_deals: List[ListedKupiDeal] = Field(default_factory=list)
    prices_updated_at: Optional[datetime] = None


class ClassificationReportRequest(BaseModel):
    """User report flagging a product as incorrectly classified."""

    store: StoreType
    product_id: str = Field(..., min_length=1, max_length=100)
    query: Optional[str] = Field(default=None, max_length=120)
    note: Optional[str] = Field(default=None, max_length=200)


class ClassificationReportResponse(BaseModel):
    """Confirmation that a classification report was queued for review."""

    reported: bool
    store: str
    product_id: str


@router.get("/suggestions", response_model=List[Suggestion])
def suggestions() -> List[Suggestion]:
    """Every search the app understands, for suggesting while typing."""
    return all_suggestions()


@router.get("/list", response_model=ProductList)
async def list_products(
    q: str = Query(..., min_length=1, max_length=100),
    filters: Optional[str] = Query(default=None, description="Comma-separated labels; replaces those the query implies"),
    limit: int = Query(default=40, ge=1, le=2000),
    include_kupi: bool = Query(default=True, description="Include brick-and-mortar flyer deals from Kupi.cz"),
    comparator: PriceComparisonService = Depends(get_comparison_service),
    kupi_client: KupiClient = Depends(get_kupi_client),
    off_images: OpenFoodFactsImageService = Depends(get_off_image_service),
) -> ProductList:
    """The search page: products of one type from both stores, ranked together, plus Kupi flyer deals."""
    query = q.strip()
    chosen = None if filters is None else [f.strip() for f in filters.split(",") if f.strip()]
    found = await asyncio.to_thread(comparator.search.search, query, chosen)
    if found.type is None:
        matches = await comparator.compare_single_item(query)
        # Unranked, so take turns: each store's own first match, then each second one
        pairs = zip_longest(matches.rohlik_ranked, matches.kosik_ranked)
        products = [p for pair in pairs for p in pair if p is not None]
        kupi_query = query
    else:
        products = found.products
        kupi_query = type_name(found.type, "cs") or query

    sliced = products[:limit]
    eans = [p.ean for p in sliced if isinstance(p, FoundProduct) and p.ean]

    async def _fetch_kupi() -> List[ListedKupiDeal]:
        if not include_kupi:
            return []
        try:
            raw_deals = await asyncio.wait_for(kupi_client.search_deals(kupi_query, limit=15), timeout=3.0)
        except Exception:
            return []
        # Exclude stores already visible natively (Rohlík & Košík)
        return [
            ListedKupiDeal.of(d)
            for d in raw_deals
            if not any(tok in d.store.lower() for tok in _ONLINE_STORE_TOKENS)
        ]

    off_map, kupi_deals = await asyncio.gather(
        off_images.lookup_many(eans),
        _fetch_kupi(),
    )

    listed_products = [
        ListedProduct.of(p, off_image_url=off_map.get(p.ean) if isinstance(p, FoundProduct) and p.ean else None)
        for p in sliced
    ]
    all_labels = {lb for lp in listed_products for lb in lp.labels}
    label_names_map = {
        lb: {"en": label_name(lb, "en"), "cs": label_name(lb, "cs")}
        for lb in sorted(all_labels)
    }

    stamps = comparator.prices.fetched_at()
    return ProductList(
        query=query,
        verified=found.type is not None,
        filters=found.filters,
        facets=found.facets,
        label_names=label_names_map,
        kinds=kinds(found.type) if found.type else [],
        related=related(found.type) if found.type else [],
        total=len(products),
        products=listed_products,
        kupi_deals=kupi_deals,
        prices_updated_at=min(stamps.values()) if stamps and found.type else None,
    )


@router.post("/report", response_model=ClassificationReportResponse)
async def report_incorrect_classification(
    payload: ClassificationReportRequest,
    review: ReviewService = Depends(get_review_service),
) -> ClassificationReportResponse:
    """Flag a product for admin review when a user spots an incorrect classification."""
    note_parts = [f"query={payload.query}" if payload.query else "", payload.note or ""]
    note = "; ".join(p for p in note_parts if p)
    reported = await asyncio.to_thread(
        review.classifications.flag_incorrect, payload.store.value, payload.product_id, note
    )
    return ClassificationReportResponse(
        reported=reported,
        store=payload.store.value,
        product_id=payload.product_id,
    )


@router.get("", response_model=ComparisonResponse)
async def compare_product(
    q: str = Query(..., min_length=1, description="Product query to compare (in English or Czech)"),
    lang: Optional[str] = Query(default="en", description="Preferred response language (en or cs)"),
    filters: Optional[str] = Query(
        default=None,
        description="Comma-separated labels such as 'frozen,bio'. Replaces the filters the query implies; "
        "empty shows every form. Available labels are in the response's facets",
    ),
    limit: int = Query(default=DEFAULT_LIMIT, ge=1, le=500, description="Maximum number of products per store"),
    comparator: PriceComparisonService = Depends(get_comparison_service),
) -> ComparisonResponse:
    """Compare prices for a type of product across Rohlik and Kosik.

    If ``verified`` is false the query is not a known type and the products are only text matches.
    """
    chosen = None if filters is None else [f.strip() for f in filters.split(",") if f.strip()]
    try:
        result = await comparator.compare_single_item(q, filters=chosen, limit=limit)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Comparison failed: {str(exc)}")


@router.post("/basket", response_model=BasketComparisonResponse)
async def compare_basket(
    payload: BasketComparisonRequest,
    comparator: PriceComparisonService = Depends(get_comparison_service),
) -> BasketComparisonResponse:
    """Compare a full shopping basket across both stores."""
    try:
        result = await comparator.compare_basket(payload.items)
        return result
    except Exception as exc:
        raise HTTPException(status_code=500, detail=f"Basket comparison failed: {str(exc)}")


@router.get("/kupi", response_model=List[KupiDeal])
async def search_kupi_deals(
    q: str = Query(..., min_length=1, description="Product query to look up across Tesco, Lidl, Penny, Kaufland, Billa, Albert"),
    comparator: PriceComparisonService = Depends(get_comparison_service),
    kupi: KupiClient = Depends(get_kupi_client),
) -> List[KupiDeal]:
    """Fetch active leaflet deals from Kupi.cz. These are text matches, not verified to be the product."""
    return await kupi.search_deals(comparator.czech_term(q), limit=12)
