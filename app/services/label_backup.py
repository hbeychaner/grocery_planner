"""Nightly backup of manual labels and databases, and restore of the labels.

Manual labels are a small readable file of their own, because they are the one part of the
catalog that cannot be rebuilt. The databases go in one dated archive, of which the newest
few are kept. The destination is a directory or an rclone remote such as
``grocery-gdrive:Grocery Planner Backups``. The outcome of the last attempt is kept on disk
so the review page can show it.
"""

import json
import logging
import re
import shutil
import sqlite3
import subprocess
import tarfile
import tempfile
import threading
from datetime import datetime, timedelta, timezone
from pathlib import Path
from typing import Optional, Sequence

from pydantic import BaseModel
from sqlalchemy import select
from sqlalchemy.orm import Session

from app.core.config import settings
from app.services.catalog import ProductRecord
from app.services.classification_store import ClassificationRecord, ClassificationService, HistoryRecord, LabelRecord
from app.services.product_typing import MANUAL

logger = logging.getLogger(__name__)

FORMAT_VERSION = 1
STATUS_PATH = settings.base_dir / "data" / "label_backup_status.json"
KEEP_ARCHIVES = 14
_ARCHIVE_NAME = re.compile(r"grocery-databases-\d{8}-\d{6}\.tar\.gz")
_running = threading.Lock()


class ManualDecision(BaseModel):
    store: str
    product_id: str
    type: Optional[str] = None
    labels: list[str]
    content_hash: str
    needs_recheck: bool = False
    decided_at: datetime


class LabelExport(BaseModel):
    version: int = FORMAT_VERSION
    exported_at: datetime
    decisions: list[ManualDecision]


class BackupStatus(BaseModel):
    """The last attempt, and when one last succeeded."""

    destination: Optional[str] = None
    attempted_at: Optional[datetime] = None
    succeeded_at: Optional[datetime] = None
    ok: Optional[bool] = None
    message: str = ""


def export_labels(service: ClassificationService) -> LabelExport:
    with Session(service.engine) as session:
        labels: dict[tuple[str, str], list[str]] = {}
        for row in session.scalars(select(LabelRecord).order_by(LabelRecord.label)):
            labels.setdefault((row.store, row.product_id), []).append(row.label)
        stmt = select(ClassificationRecord).where(ClassificationRecord.status == MANUAL)
        decisions = [
            ManualDecision(
                store=r.store,
                product_id=r.product_id,
                type=r.type,
                labels=labels.get((r.store, r.product_id), []),
                content_hash=r.content_hash,
                needs_recheck=r.needs_recheck,
                decided_at=r.classified_at,
            )
            for r in session.scalars(stmt.order_by(ClassificationRecord.store, ClassificationRecord.product_id))
        ]
    return LabelExport(exported_at=datetime.now(timezone.utc), decisions=decisions)


def restore_labels(service: ClassificationService, export: LabelExport, dry_run: bool = False) -> tuple[int, int]:
    """Merge decisions in, returning (restored, skipped).

    Only products named in the export are touched, and a newer decision already there is
    kept. Each replacement is added to the product's history. ``dry_run`` only counts.
    """
    if export.version != FORMAT_VERSION:
        raise ValueError(f"unsupported export version {export.version}")
    restored = skipped = 0
    with Session(service.engine) as session, session.begin():
        for decision in export.decisions:
            key = (decision.store, decision.product_id)
            record = session.get(ClassificationRecord, key)
            if record is not None and record.status == MANUAL and record.classified_at >= decision.decided_at:
                skipped += 1
                continue
            restored += 1
            if dry_run:
                continue
            product = session.get(ProductRecord, key)
            old_type, old_status = (record.type, record.status) if record else (None, None)
            if record is None:
                record = ClassificationRecord(store=key[0], product_id=key[1])
                session.add(record)
            record.type = decision.type
            record.status = MANUAL
            record.reason = "restored from backup"
            record.rules_version = ""
            record.content_hash = decision.content_hash
            changed_since = product is not None and product.content_hash != decision.content_hash
            record.needs_recheck = decision.needs_recheck or changed_since
            record.classified_at = decision.decided_at
            for old in session.scalars(
                select(LabelRecord).where(LabelRecord.store == key[0], LabelRecord.product_id == key[1])
            ):
                session.delete(old)
            session.flush()
            session.add_all(
                LabelRecord(store=key[0], product_id=key[1], label=label, evidence="manual")
                for label in decision.labels
            )
            session.add(
                HistoryRecord(
                    store=key[0],
                    product_id=key[1],
                    old_type=old_type,
                    new_type=decision.type,
                    old_status=old_status,
                    new_status=MANUAL,
                    labels=decision.labels,
                    reason="restored from backup",
                    changed_at=datetime.now(timezone.utc).replace(tzinfo=None),
                )
            )
    return restored, skipped


def database_files() -> list[Path]:
    return [settings.price_history_db_path, settings.users_db_path, settings.translation_db_path]


def _is_remote(destination: str) -> bool:
    return re.match(r"[\w-]+:", destination) is not None


def _rclone(*args: str) -> str:
    rclone = shutil.which("rclone")
    if rclone is None:
        raise RuntimeError("rclone is not installed")
    done = subprocess.run([rclone, *args], capture_output=True, text=True, timeout=1800)
    if done.returncode != 0:
        raise RuntimeError(done.stderr.strip()[-500:] or f"rclone {args[0]} failed")
    return done.stdout


def _put(source: Path, destination: str) -> None:
    """Copy a file into the destination. rclone compares checksums after an upload."""
    if _is_remote(destination):
        _rclone("copyto", str(source), f"{destination.rstrip('/')}/{source.name}")
        return
    folder = Path(destination).expanduser()
    folder.mkdir(parents=True, exist_ok=True)
    shutil.copyfile(source, folder / source.name)


def _prune_archives(destination: str) -> None:
    """Remove all but the newest database archives; any other file is left alone."""
    remote = _is_remote(destination)
    folder = Path(destination).expanduser()
    names = _rclone("lsf", "--files-only", destination).splitlines() if remote else [p.name for p in folder.iterdir()]
    archives = sorted((n for n in names if _ARCHIVE_NAME.fullmatch(n)), reverse=True)
    for name in archives[KEEP_ARCHIVES:]:
        if remote:
            _rclone("deletefile", f"{destination.rstrip('/')}/{name}")
        else:
            (folder / name).unlink()


def _archive_databases(databases: Sequence[Path], archive: Path) -> None:
    """Pack a consistent, checked copy of each database, which may be in use meanwhile."""
    with tarfile.open(archive, "w:gz", compresslevel=6) as tar:
        for database in databases:
            if not database.exists():
                raise RuntimeError(f"{database.name} is missing")
            copy = archive.with_name(database.name)
            source, target = sqlite3.connect(database), sqlite3.connect(copy)
            try:
                source.backup(target)
                (result,) = target.execute("PRAGMA quick_check(1)").fetchone()
            finally:
                target.close()
                source.close()
            if result != "ok":
                raise RuntimeError(f"{database.name} is damaged: {result}")
            tar.add(copy, arcname=database.name)
            copy.unlink()


def read_status(status_path: Path = STATUS_PATH) -> BackupStatus:
    status = BackupStatus()
    if status_path.exists():
        status = BackupStatus.model_validate_json(status_path.read_text(encoding="utf-8"))
    status.destination = settings.backup_destination
    return status


def run_backup(
    service: ClassificationService,
    destination: str,
    status_path: Path = STATUS_PATH,
    databases: Sequence[Path] = (),
) -> BackupStatus:
    """Back up to ``destination`` and record the outcome, whether it worked or not."""
    with _running:
        status = read_status(status_path)
        now = datetime.now(timezone.utc)
        status.destination, status.attempted_at = destination, now
        try:
            export = export_labels(service)
            with tempfile.TemporaryDirectory() as tmp:
                labels = Path(tmp) / f"manual-labels-{now:%Y%m%d-%H%M%S}.json"
                labels.write_text(
                    json.dumps(export.model_dump(mode="json"), ensure_ascii=False, indent=1), encoding="utf-8"
                )
                _put(labels, destination)
                if databases:
                    archive = Path(tmp) / f"grocery-databases-{now:%Y%m%d-%H%M%S}.tar.gz"
                    _archive_databases(databases, archive)
                    _put(archive, destination)
                    _prune_archives(destination)
            status.ok, status.succeeded_at = True, now
            status.message = (
                f"{len(export.decisions)} manual decision(s) and {len(databases)} database(s) written to {destination}"
            )
        except Exception as exc:  # recorded and shown, never swallowed
            logger.error("Backup failed: %s", exc)
            status.ok, status.message = False, str(exc)
        status_path.parent.mkdir(parents=True, exist_ok=True)
        status_path.write_text(status.model_dump_json(), encoding="utf-8")
        return status


def backup_is_due(status: BackupStatus, now: Optional[datetime] = None) -> bool:
    now = now or datetime.now(timezone.utc)
    return status.succeeded_at is None or now - status.succeeded_at >= timedelta(hours=23)
