import asyncio
from datetime import datetime
from decimal import Decimal
from itertools import zip_longest
from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import get_comparison_service, get_kupi_client
from app.clients.kupi import KupiClient, KupiDeal
from app.models.comparison import (
    BasketComparisonRequest,
    BasketComparisonResponse,
    ComparisonResponse,
)
from app.models.enums import StoreType, UnitType
from app.models.product import Facet, FoundProduct
from app.services.comparator import DEFAULT_LIMIT, PriceComparisonService
from app.services.product_search import base_unit
from app.services.suggestions import Suggestion, all_suggestions, kinds, related

router = APIRouter()


class ListedProduct(BaseModel):
    """One row of the search page."""

    store: StoreType
    product_id: str
    name: str
    price: Decimal
    original_price: Optional[Decimal] = None
    unit: UnitType = Field(..., description="What unit_price is per: kg, l or a piece")
    unit_price: Optional[Decimal] = None
    pack: Optional[Decimal] = Field(default=None, description="Pack size in that unit")
    url: Optional[str] = None
    section: Optional[str] = None
    secondary: bool = False

    @classmethod
    def of(cls, product: FoundProduct) -> "ListedProduct":
        pack = round(product.price / product.unit_price, 3) if product.unit_price else None
        shown = product.model_dump(include=set(cls.model_fields) - {"unit", "pack"})
        return cls(**shown, unit=base_unit(product), pack=pack)


class ProductList(BaseModel):
    """Both stores' products in one list, best value first."""

    query: str
    verified: bool = Field(..., description="False when the products are only the stores' own text matches")
    filters: List[str] = Field(default_factory=list)
    facets: List[Facet] = Field(default_factory=list)
    kinds: List[Suggestion] = Field(default_factory=list, description="Narrower searches, for a broad one like cheese")
    related: List[Suggestion] = Field(default_factory=list)
    total: int
    products: List[ListedProduct]
    prices_updated_at: Optional[datetime] = None


@router.get("/suggestions", response_model=List[Suggestion])
def suggestions() -> List[Suggestion]:
    """Every search the app understands, for suggesting while typing."""
    return all_suggestions()


@router.get("/list", response_model=ProductList)
async def list_products(
    q: str = Query(..., min_length=1, max_length=100),
    filters: Optional[str] = Query(default=None, description="Comma-separated labels; replaces those the query implies"),
    limit: int = Query(default=40, ge=1, le=2000),
    comparator: PriceComparisonService = Depends(get_comparison_service),
) -> ProductList:
    """The search page: products of one type from both stores, ranked together."""
    query = q.strip()
    chosen = None if filters is None else [f.strip() for f in filters.split(",") if f.strip()]
    found = await asyncio.to_thread(comparator.search.search, query, chosen)
    if found.type is None:
        matches = await comparator.compare_single_item(query)
        # Unranked, so take turns: each store's own first match, then each second one
        pairs = zip_longest(matches.rohlik_ranked, matches.kosik_ranked)
        products = [p for pair in pairs for p in pair if p is not None]
    else:
        products = found.products
    stamps = comparator.prices.fetched_at()
    return ProductList(
        query=query,
        verified=found.type is not None,
        filters=found.filters,
        facets=found.facets,
        kinds=kinds(found.type) if found.type else [],
        related=related(found.type) if found.type else [],
        total=len(products),
        products=[ListedProduct.of(p) for p in products[:limit]],
        prices_updated_at=min(stamps.values()) if stamps and found.type else None,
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
