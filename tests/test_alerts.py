"""Tests for the emails about failing background jobs."""

from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Any, List, Tuple

import pytest

from app.core.config import settings
from app.services import alerts
from app.services.alerts import REMIND_AFTER, AlertService, backup_problems, import_problems, price_problems
from app.services.catalog_ingest import IngestError
from app.services.catalog_update import ImportStatus, StoreStatus
from app.services.label_backup import BackupStatus
from tests.conftest import Shop

NOW = datetime(2026, 12, 26, 9, 0, tzinfo=timezone.utc)


@pytest.fixture(autouse=True)
def configured(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr(settings, "alert_email", "me@example.com")
    monkeypatch.setattr(settings, "alert_email_password", "secret")


@pytest.fixture
def sent() -> List[Tuple[str, str]]:
    return []


@pytest.fixture
def service(tmp_path: Path, sent: List[Tuple[str, str]]) -> AlertService:
    return AlertService(tmp_path / "state.json", lambda subject, body: sent.append((subject, body)))


def test_one_email_then_daily_reminders_then_recovery(service: AlertService, sent: List[Tuple[str, str]]) -> None:
    service.report({"backup": None}, NOW)
    for hour in range(3):
        service.report({"backup": "disk full"}, NOW + timedelta(hours=hour))
    assert [s for s, _ in sent] == ["Grocery Planner: backup failed"]
    assert "disk full" in sent[0][1]

    service.report({"backup": "disk full"}, NOW + REMIND_AFTER)
    service.report({"backup": None}, NOW + timedelta(days=2))
    service.report({"backup": None}, NOW + timedelta(days=3))
    assert [s for s, _ in sent][1:] == ["Grocery Planner: backup is still failing", "Grocery Planner: backup works again"]
    assert "26 Dec 2026, 09:00 UTC" in sent[2][1]


def test_a_restart_does_not_repeat_an_email(service: AlertService, sent: List[Tuple[str, str]]) -> None:
    service.report({"backup": "x"}, NOW)
    AlertService(service.state_path, service.send).report({"backup": "x"}, NOW + timedelta(hours=1))
    assert len(sent) == 1


def test_an_email_that_cannot_be_sent_is_tried_again(tmp_path: Path) -> None:
    attempts: List[str] = []

    def send(subject: str, body: str) -> None:
        attempts.append(subject)
        if len(attempts) == 1:
            raise OSError("no network")

    service = AlertService(tmp_path / "state.json", send)
    for hour in range(3):
        service.report({"backup": "x"}, NOW + timedelta(hours=hour))
    assert len(attempts) == 2


def test_nothing_is_sent_without_settings(
    service: AlertService, sent: List[Tuple[str, str]], monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(settings, "alert_email_password", None)
    service.report({"backup": "x"}, NOW)
    assert sent == [] and not service.state_path.exists()


def test_a_damaged_state_file_does_not_stop_the_job(service: AlertService) -> None:
    service.state_path.write_text("{")
    service.report({"backup": "x"}, NOW)


def test_a_failed_refresh_is_a_problem_until_prices_are_fresh(shop: Shop, monkeypatch: pytest.MonkeyPatch) -> None:
    shop.add("rohlik", "Máslo", "butter")
    shop.add("kosik", "Máslo", "butter")
    monkeypatch.setattr(shop.prices, "_fetch_rohlik", lambda: shop.stock["rohlik"])

    def fail() -> Any:
        raise IngestError("changed")

    monkeypatch.setattr(shop.prices, "_fetch_kosik", fail)
    shop.prices.refresh()
    assert price_problems(shop.prices) == {"Rohlík price refresh": None, "Košík price refresh": "changed"}

    monkeypatch.setattr(shop.prices, "_fetch_kosik", lambda: shop.stock["kosik"])
    shop.prices.refresh()
    assert price_problems(shop.prices) == {"Rohlík price refresh": None, "Košík price refresh": None}


def test_old_prices_after_a_restart_are_not_a_recovery(shop: Shop) -> None:
    shop.add("rohlik", "Máslo", "butter")
    shop.prices.save("rohlik", shop.stock["rohlik"], now=datetime.now(timezone.utc) - timedelta(days=2))
    assert price_problems(shop.prices) == {}


def test_import_and_backup_outcomes() -> None:
    stores = {"kosik": StoreStatus(ok=False, error="gone"), "rohlik": StoreStatus(ok=True)}
    assert import_problems(ImportStatus(stores=stores)) == {"Košík product import": "gone", "Rohlík product import": None}
    assert backup_problems(BackupStatus()) == {}
    assert backup_problems(BackupStatus(ok=False, message="quota")) == {"backup": "quota"}


def test_email_goes_from_the_account_to_itself(monkeypatch: pytest.MonkeyPatch) -> None:
    calls: List[Any] = []

    class FakeSmtp:
        def __init__(self, host: str, port: int, timeout: float) -> None:
            calls.append((host, port))

        def __enter__(self) -> "FakeSmtp":
            return self

        def __exit__(self, *args: Any) -> None:
            return None

        def login(self, user: str, password: str) -> None:
            calls.append((user, password))

        def send_message(self, message: Any) -> None:
            calls.append((message["From"], message["To"], message["Subject"]))

    monkeypatch.setattr(alerts.smtplib, "SMTP_SSL", FakeSmtp)
    alerts.send_email("Košík failed", "Důvod")
    assert calls == [("smtp.gmail.com", 465), ("me@example.com", "secret"), ("me@example.com", "me@example.com", "Košík failed")]
