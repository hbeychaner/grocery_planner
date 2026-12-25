"""Tests for the review page's endpoints and for backing up manual labels."""

import sqlite3
import tarfile
from collections import Counter
from datetime import datetime, timezone
from pathlib import Path

import pytest
import yaml
from fastapi.testclient import TestClient

from app.api import deps
from app.main import app
from app.services import label_backup
from app.services.catalog import CatalogProduct, CatalogService
from app.services.classification_store import ClassificationService
from app.services.label_backup import (
    KEEP_ARCHIVES,
    backup_is_due,
    export_labels,
    read_status,
    restore_labels,
    run_backup,
)
from app.services.names import TYPE_NAMES_PATH
from app.services.review import ReviewService
from scripts.vm_merge_env import merge

MILK = CatalogProduct(
    store="rohlik", id="1", name="Čerstvé mléko 3,5%", category=["Mléko a mléčné nápoje", "Čerstvé"]
)
UNKNOWN = CatalogProduct(store="rohlik", id="2", name="Záhada", category=["Jiné"])


def _classifications(*products: CatalogProduct) -> ClassificationService:
    catalog = CatalogService(":memory:")  # type: ignore[arg-type]
    catalog.save("rohlik", products)
    service = ClassificationService(catalog)
    service.apply_rules()
    return service


@pytest.fixture
def review() -> ReviewService:
    return ReviewService(_classifications(MILK, UNKNOWN))


@pytest.fixture
def client(review: ReviewService):
    app.dependency_overrides[deps.get_review_service] = lambda: review
    app.dependency_overrides[deps.require_admin] = lambda: None
    yield TestClient(app)
    app.dependency_overrides.clear()


def test_review_endpoints_need_an_admin() -> None:
    assert TestClient(app).get("/api/v1/review/summary").status_code == 401


def test_queue_decision_history_and_revert(client: TestClient) -> None:
    base = "/api/v1/review/products"
    queue = client.get(f"{base}?queue=true").json()
    assert [i["product_id"] for i in queue["items"]] == ["2"]

    saved = client.put(f"{base}/rohlik/2", json={"type": "milk", "labels": ["long_life"]}).json()
    assert (saved["type"], saved["status"], list(saved["labels"])) == ("milk", "manual", ["long_life"])
    assert client.get(f"{base}?queue=true").json()["total"] == 0
    assert client.get("/api/v1/review/summary").json()["types"] == {"milk": 2}
    assert len(client.get(f"{base}/rohlik/2/history").json()) == 2

    reverted = client.delete(f"{base}/rohlik/2").json()
    assert (reverted["type"], reverted["status"]) == (None, "needs_review")


def test_every_type_and_label_has_its_own_name_in_both_languages(client: TestClient) -> None:
    options = client.get("/api/v1/review/options").json()
    named = yaml.safe_load(TYPE_NAMES_PATH.read_text(encoding="utf-8"))
    assert set(named) == set(options["types"])
    for language in ("en", "cs"):
        for kind in ("types", "labels"):
            names = [name[language].lower() for name in options[kind].values()]
            assert not [name for name, count in Counter(names).items() if count > 1]
            assert not [name for name in names if "_" in name]
    assert options["types"]["cat_food_wet"]["en"] == "wet cat food"
    assert options["labels"]["contains:blueberries"] == {"en": "Contains: blueberries", "cs": "Obsahuje: borůvky", "words": []}


def test_bad_decisions_are_refused(client: TestClient) -> None:
    base = "/api/v1/review/products/rohlik"
    assert client.put(f"{base}/2", json={"type": "unicorn"}).status_code == 422
    assert client.put(f"{base}/2", json={"type": "milk", "labels": ["shiny"]}).status_code == 422
    assert client.put(f"{base}/999", json={"type": "milk"}).status_code == 404


def test_audit_search_ignores_accents(client: TestClient) -> None:
    found = client.get("/api/v1/review/products?type=milk&q=cerstve").json()
    assert [i["product_id"] for i in found["items"]] == ["1"]


def test_backup_restores_into_an_empty_database(review: ReviewService, tmp_path: Path) -> None:
    review.decide("rohlik", "2", "milk", ["bio"])
    status = run_backup(review.classifications, str(tmp_path / "out"), tmp_path / "status.json")
    assert status.ok, status.message
    (exported,) = (tmp_path / "out").iterdir()

    empty = ClassificationService(CatalogService(":memory:"))  # type: ignore[arg-type]
    export = export_labels(review.classifications).model_validate_json(exported.read_text("utf-8"))
    assert restore_labels(empty, export) == (1, 0)
    assert restore_labels(empty, export) == (0, 1)

    # The next import brings the product back; the restored decision stands
    empty.catalog.save("rohlik", [MILK, UNKNOWN])
    empty.apply_rules()
    restored = empty.get_all()[("rohlik", "2")]
    assert (restored.type, restored.status, restored.labels) == ("milk", "manual", ["bio"])
    assert empty.needs_recheck() == []


def test_failed_backup_is_recorded_and_stays_due(review: ReviewService, tmp_path: Path) -> None:
    blocker = tmp_path / "a-file"
    blocker.write_text("not a directory")

    status = run_backup(review.classifications, str(blocker), tmp_path / "status.json")

    assert status.ok is False and status.message
    assert read_status(tmp_path / "status.json").ok is False
    assert backup_is_due(status, datetime.now(timezone.utc))


def test_backup_archives_databases_and_keeps_the_newest(review: ReviewService, tmp_path: Path) -> None:
    database = tmp_path / "users.db"
    with sqlite3.connect(database) as db:
        db.execute("PRAGMA journal_mode=WAL")
        db.execute("CREATE TABLE t (x)")
        db.execute("INSERT INTO t VALUES (7)")
    out = tmp_path / "out"
    out.mkdir()
    old = [f"grocery-databases-202001{day:02}-000000.tar.gz" for day in range(1, KEEP_ARCHIVES + 1)]
    for name in [*old, "holiday-photo.tar.gz"]:
        (out / name).touch()

    status = run_backup(review.classifications, str(out), tmp_path / "status.json", [database])

    assert status.ok, status.message
    archives = sorted(out.glob("grocery-databases-*"))
    assert [a.name for a in archives[:-1]] == old[1:]
    assert (out / "holiday-photo.tar.gz").exists()
    with tarfile.open(archives[-1]) as tar:
        tar.extractall(tmp_path / "restored", filter="data")
    with sqlite3.connect(tmp_path / "restored" / "users.db") as db:
        assert db.execute("SELECT x FROM t").fetchall() == [(7,)]


def test_backup_fails_when_a_database_is_missing_or_damaged(review: ReviewService, tmp_path: Path) -> None:
    damaged = tmp_path / "users.db"
    damaged.write_bytes(b"not a database" * 100)
    for database in (tmp_path / "missing.db", damaged):
        status = run_backup(review.classifications, str(tmp_path / "out"), tmp_path / "status.json", [database])
        assert status.ok is False and status.message
    assert not list((tmp_path / "out").glob("grocery-databases-*"))
    assert not (tmp_path / "missing.db").exists()


def test_backup_covers_every_database() -> None:
    assert {path.name for path in label_backup.database_files()} == {"price_history.db", "users.db", "translations.db"}


def test_backup_uploads_with_rclone(
    review: ReviewService, tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    calls: list[tuple[str, ...]] = []
    old = [f"grocery-databases-202001{day:02}-000000.tar.gz" for day in range(1, KEEP_ARCHIVES + 2)]

    def rclone(*args: str) -> str:
        calls.append(args)
        return "\n".join([*old, "other.txt"]) if args[0] == "lsf" else ""

    monkeypatch.setattr(label_backup, "_rclone", rclone)
    database = tmp_path / "users.db"
    sqlite3.connect(database).close()

    status = run_backup(review.classifications, "drive:My Backups", tmp_path / "status.json", [database])

    assert status.ok, status.message
    assert [c[0] for c in calls] == ["copyto", "copyto", "lsf", "deletefile"]
    assert calls[0][2].startswith("drive:My Backups/manual-labels-")
    assert calls[1][2].startswith("drive:My Backups/grocery-databases-")
    assert calls[3][1] == f"drive:My Backups/{old[0]}"


def test_merging_labels_previews_first_and_keeps_newer_and_unrelated_decisions(review: ReviewService) -> None:
    review.decide("rohlik", "2", "milk", ["bio"])
    export = export_labels(review.classifications)
    live = _classifications(MILK, UNKNOWN)

    assert restore_labels(live, export, dry_run=True) == (1, 0)
    assert live.get_all()[("rohlik", "2")].status == "needs_review"

    live.set_manual("rohlik", "2", "cream", [])  # decided on the live site afterwards
    assert restore_labels(live, export) == (0, 1)
    assert live.get_all()[("rohlik", "2")].type == "cream"
    assert live.get_all()[("rohlik", "1")].status == "automatic"


def test_env_upload_keeps_settings_only_the_server_has() -> None:
    merged = merge("A=new\nB=\nD=4\n", "A=old\nB=server\nADMIN_EMAILS=me@example.com\n")

    assert merged == "A=new\nB=server\nADMIN_EMAILS=me@example.com\nD=4\n"
