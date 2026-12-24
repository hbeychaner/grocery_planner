"""Tests for stored classifications: history, preview and manual decisions."""

from sqlalchemy import func, select
from sqlalchemy.orm import Session

from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService, HistoryRecord

MILK = CatalogProduct(
    store="rohlik",
    id="1",
    name="Čerstvé mléko plnotučné 3,5%",
    category=["Mléčné a chlazené", "Mléko a mléčné nápoje", "Čerstvé"],
)


def _service(*products: CatalogProduct) -> ClassificationService:
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    catalog.save("rohlik", products)
    return ClassificationService(catalog)


def _history_rows(service: ClassificationService) -> int:
    with Session(service.engine) as session:
        return session.scalar(select(func.count()).select_from(HistoryRecord)) or 0


def test_preview_writes_nothing_and_reapplying_adds_no_history() -> None:
    service = _service(MILK)

    assert len(service.apply_rules(dry_run=True)) == 1
    assert service.get_all() == {}

    service.apply_rules()
    stored = service.get_all()[("rohlik", "1")]
    assert (stored.type, stored.labels) == ("milk", ["fresh", "whole"])
    assert stored.evidence["fresh"] == "category"

    assert service.apply_rules() == []
    assert _history_rows(service) == 1


def test_manual_decision_survives_and_is_flagged_when_the_store_changes_it() -> None:
    service = _service(MILK)
    service.apply_rules()
    service.set_manual("rohlik", "1", "cream", ["bio"])

    service.apply_rules()
    stored = service.get_all()[("rohlik", "1")]
    assert (stored.type, stored.status, stored.labels) == ("cream", "manual", ["bio"])
    assert service.needs_recheck() == []

    service.catalog.save("rohlik", [MILK.model_copy(update={"name": "Smetana"})])
    service.apply_rules()
    assert service.needs_recheck() == [("rohlik", "1")]
    assert service.get_all()[("rohlik", "1")].type == "cream"
