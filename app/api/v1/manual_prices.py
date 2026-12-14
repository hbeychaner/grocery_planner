from datetime import date
from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import get_price_history_service, require_admin
from app.services.price_history import Grocer, ManualPriceEntry, PriceHistoryService

router = APIRouter(dependencies=[Depends(require_admin)])


class CreateGrocerRequest(BaseModel):
    """Payload to create a grocer."""

    name: str = Field(..., min_length=1, max_length=80)


class ManualPriceRequest(BaseModel):
    """Manual price observation. A unit price wins; otherwise price + package size infer it."""

    grocer_id: int
    item_query: str = Field(..., min_length=1)
    recorded_on: date
    unit_price: Optional[float] = Field(default=None, gt=0)
    unit_type: Optional[str] = Field(default=None, description="kg, l or pcs (required with unit_price)")
    price: Optional[float] = Field(default=None, gt=0, description="Shelf price of the package")
    package_size: Optional[float] = Field(default=None, gt=0)
    package_unit: Optional[str] = Field(default=None, description="kg, g, l, ml or pcs")
    product_name: Optional[str] = Field(default=None, max_length=200)
    brand: Optional[str] = Field(default=None, max_length=100)


@router.get("/grocers", response_model=list[Grocer])
async def list_grocers(history: PriceHistoryService = Depends(get_price_history_service)) -> list[Grocer]:
    """List grocers available for manual price entry."""
    return history.list_grocers()


@router.post("/grocers", response_model=Grocer)
async def create_grocer(
    payload: CreateGrocerRequest, history: PriceHistoryService = Depends(get_price_history_service)
) -> Grocer:
    """Create a grocer (returns the existing one if the name is already used)."""
    try:
        return history.add_grocer(payload.name)
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.get("/prices", response_model=list[ManualPriceEntry])
async def list_manual_prices(
    grocer_id: Optional[int] = None,
    item_query: Optional[str] = None,
    limit: int = Query(default=50, ge=1, le=500),
    history: PriceHistoryService = Depends(get_price_history_service),
) -> list[ManualPriceEntry]:
    """List recent manually entered prices."""
    return history.list_manual_prices(grocer_id=grocer_id, item_query=item_query, limit=limit)


@router.post("/prices", response_model=ManualPriceEntry)
async def add_manual_price(
    payload: ManualPriceRequest, history: PriceHistoryService = Depends(get_price_history_service)
) -> ManualPriceEntry:
    """Record a price observed in a physical store on a given date."""
    try:
        return history.record_manual_price(**payload.model_dump())
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/prices/{entry_id}")
async def delete_manual_price(
    entry_id: int, history: PriceHistoryService = Depends(get_price_history_service)
) -> dict[str, bool]:
    """Delete a manual entry."""
    if not history.delete_manual_price(entry_id):
        raise HTTPException(status_code=404, detail="Manual entry not found")
    return {"deleted": True}
