"""Unit tests for automatic monthly ČSÚ & US BLS benchmark refresh scheduling."""

from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Dict, List

import pytest
from sqlalchemy.orm import Session

from app.main import _benchmark_is_stale
from app.services.bls_client import BlsPriceIngestionService
from app.services.price_history import PriceHistoryService, PriceSnapshotRecord


def test_benchmark_is_stale_across_month_and_year_boundaries() -> None:
    dec_31 = datetime(2026, 12, 31, 12, 0, tzinfo=timezone.utc)
    assert _benchmark_is_stale(None, dec_31) is True
    assert _benchmark_is_stale(datetime(2026, 10, 1, tzinfo=timezone.utc), dec_31) is True
    assert _benchmark_is_stale(datetime(2026, 11, 1, tzinfo=timezone.utc), dec_31) is False

    jan_15 = datetime(2027, 1, 15, 12, 0, tzinfo=timezone.utc)
    assert _benchmark_is_stale(datetime(2026, 11, 1, tzinfo=timezone.utc), jan_15) is True
    assert _benchmark_is_stale(datetime(2026, 12, 1, tzinfo=timezone.utc), jan_15) is False


def test_get_latest_benchmark_snapshot_at_returns_max_for_store() -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    assert history.get_latest_benchmark_snapshot_at("csu") is None

    with Session(history.engine) as session:
        session.add_all(
            [
                PriceSnapshotRecord(
                    item_query="butter",
                    store="csu",
                    product_id="csu_1",
                    product_name="Máslo",
                    price=60.0,
                    unit_price=240.0,
                    unit_type="kg",
                    recorded_at=datetime(2026, 10, 1, tzinfo=timezone.utc),
                ),
                PriceSnapshotRecord(
                    item_query="butter",
                    store="csu",
                    product_id="csu_1",
                    product_name="Máslo",
                    price=62.0,
                    unit_price=248.0,
                    unit_type="kg",
                    recorded_at=datetime(2026, 11, 1, tzinfo=timezone.utc),
                ),
                PriceSnapshotRecord(
                    item_query="butter",
                    store="bls",
                    product_id="bls_1",
                    product_name="Butter",
                    price=110.0,
                    unit_price=242.0,
                    unit_type="kg",
                    recorded_at=datetime(2026, 9, 1, tzinfo=timezone.utc),
                ),
            ]
        )
        session.commit()

    assert history.get_latest_benchmark_snapshot_at("csu") == datetime(2026, 11, 1, tzinfo=timezone.utc)
    assert history.get_latest_benchmark_snapshot_at("bls") == datetime(2026, 9, 1, tzinfo=timezone.utc)
    history.close()


async def test_bls_ingest_defaults_end_year_to_current_utc_year(monkeypatch: pytest.MonkeyPatch) -> None:
    history = PriceHistoryService(db_path=Path(":memory:"))
    service = BlsPriceIngestionService(history=history)
    captured_payloads: List[Dict[str, Any]] = []

    class _FakeResp:
        def __init__(self, status_code: int, body: Dict[str, Any]) -> None:
            self.status_code = status_code
            self._body = body

        def json(self) -> Dict[str, Any]:
            return self._body

    class _FakeClient:
        def __init__(self, *args: Any, **kwargs: Any) -> None:
            pass

        async def __aenter__(self) -> "_FakeClient":
            return self

        async def __aexit__(self, *args: Any) -> None:
            return None

        async def get(self, url: str, params: Dict[str, Any] | None = None) -> _FakeResp:
            _ = (url, params)
            return _FakeResp(200, {"rates": {"2026-11-01": {"CZK": 23.5}}})

        async def post(self, url: str, json: Dict[str, Any]) -> _FakeResp:
            _ = url
            captured_payloads.append(json)
            return _FakeResp(200, {"Results": {"series": []}})

    monkeypatch.setattr("app.services.bls_client.httpx.AsyncClient", _FakeClient)
    await service.ingest_all()
    history.close()

    expected_year = str(datetime.now(timezone.utc).year)
    assert captured_payloads
    assert all(p["endyear"] == expected_year for p in captured_payloads)
