"""Admin endpoints for the product review page."""

from typing import Optional

from fastapi import APIRouter, Depends, HTTPException, Query
from pydantic import BaseModel, Field

from app.api.deps import get_catalog_updater, get_review_service, require_admin
from app.services.catalog_update import CatalogUpdater, ImportStatus
from app.services.label_backup import BackupStatus, database_files, read_status, run_backup
from app.services.review import HistoryEntry, ReviewItem, ReviewOptions, ReviewPage, ReviewService, ReviewSummary

router = APIRouter(dependencies=[Depends(require_admin)])


class Decision(BaseModel):
    """A person's answer for one product. A null type means "not tracked"."""

    type: Optional[str] = None
    labels: list[str] = Field(default_factory=list, max_length=60)


@router.get("/options", response_model=ReviewOptions)
def options(review: ReviewService = Depends(get_review_service)) -> ReviewOptions:
    return review.options()


@router.get("/summary", response_model=ReviewSummary)
def summary(review: ReviewService = Depends(get_review_service)) -> ReviewSummary:
    return review.summary()


@router.get("/products", response_model=ReviewPage)
def products(
    queue: bool = False,
    type: Optional[str] = None,
    status: Optional[str] = None,
    q: str = "",
    limit: int = Query(default=20, ge=1, le=100),
    offset: int = Query(default=0, ge=0),
    sample: bool = False,
    review: ReviewService = Depends(get_review_service),
) -> ReviewPage:
    return review.items(queue, type, status, q, limit, offset, sample)


@router.put("/products/{store}/{product_id}", response_model=ReviewItem)
def decide(
    store: str, product_id: str, decision: Decision, review: ReviewService = Depends(get_review_service)
) -> ReviewItem:
    try:
        return review.decide(store, product_id, decision.type, decision.labels)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc
    except ValueError as exc:
        raise HTTPException(status_code=422, detail=str(exc)) from exc


@router.delete("/products/{store}/{product_id}", response_model=ReviewItem)
def revert(store: str, product_id: str, review: ReviewService = Depends(get_review_service)) -> ReviewItem:
    try:
        return review.revert(store, product_id)
    except LookupError as exc:
        raise HTTPException(status_code=404, detail=str(exc)) from exc


@router.get("/products/{store}/{product_id}/history", response_model=list[HistoryEntry])
def history(store: str, product_id: str, review: ReviewService = Depends(get_review_service)) -> list[HistoryEntry]:
    return review.history(store, product_id)


@router.get("/import", response_model=ImportStatus)
def import_status(updater: CatalogUpdater = Depends(get_catalog_updater)) -> ImportStatus:
    """When new products were last imported from each store, and what that added."""
    return updater.status()


@router.get("/backup", response_model=BackupStatus)
def backup_status() -> BackupStatus:
    return read_status()


@router.post("/backup", response_model=BackupStatus)
def backup_now(review: ReviewService = Depends(get_review_service)) -> BackupStatus:
    destination = read_status().destination
    if not destination:
        raise HTTPException(status_code=409, detail="No backup destination is configured")
    return run_backup(review.classifications, destination, databases=database_files())
