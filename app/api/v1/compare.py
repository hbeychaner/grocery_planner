from typing import List, Optional
from fastapi import APIRouter, Depends, HTTPException, Query
from app.api.deps import get_comparison_service, get_kupi_client
from app.clients.kupi import KupiClient, KupiDeal
from app.models.comparison import (
    BasketComparisonRequest,
    BasketComparisonResponse,
    ComparisonResponse,
)
from app.services.comparator import DEFAULT_LIMIT, PriceComparisonService

router = APIRouter()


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
