"""Emails about background jobs that fail, and about their recovery.

One email when a job starts failing, a reminder each day it still fails, and one when it
works again. What was sent is kept on disk, so a restart neither repeats nor forgets it.
"""

import logging
import smtplib
import threading
from datetime import datetime, timedelta, timezone
from email.message import EmailMessage
from pathlib import Path
from typing import Callable, Dict, Optional

from pydantic import BaseModel, Field

from app.core.config import settings
from app.services.catalog_update import ImportStatus
from app.services.label_backup import BackupStatus
from app.services.store_prices import StorePriceService

logger = logging.getLogger(__name__)

STATE_PATH = settings.base_dir / "data" / "alert_state.json"
SMTP_HOST = "smtp.gmail.com"
SMTP_PORT = 465
# A little under a day, because the jobs are checked hourly
REMIND_AFTER = timedelta(hours=23)
STORE_NAMES = {"rohlik": "Rohlík", "kosik": "Košík"}

# What is wrong with each job; None means it works
Problems = Dict[str, Optional[str]]


class Failure(BaseModel):
    since: datetime
    last_sent: datetime


class AlertState(BaseModel):
    failing: Dict[str, Failure] = Field(default_factory=dict)


def send_email(subject: str, body: str) -> None:
    """Send from the configured Gmail account to itself."""
    account, password = settings.alert_email, settings.alert_email_password
    if not account or not password:
        raise RuntimeError("ALERT_EMAIL and ALERT_EMAIL_PASSWORD are not set")
    message = EmailMessage()
    message["Subject"], message["From"], message["To"] = subject, account, account
    message.set_content(body)
    with smtplib.SMTP_SSL(SMTP_HOST, SMTP_PORT, timeout=30) as smtp:
        smtp.login(account, password)
        smtp.send_message(message)


class AlertService:
    """Decides which emails a job's outcome calls for."""

    def __init__(self, state_path: Path = STATE_PATH, send: Callable[[str, str], None] = send_email) -> None:
        self.state_path = state_path
        self.send = send
        self._lock = threading.Lock()

    @property
    def enabled(self) -> bool:
        return bool(settings.alert_email and settings.alert_email_password)

    def report(self, problems: Problems, now: Optional[datetime] = None) -> None:
        """Send the emails that are due. Never raises: an alert must not stop the job it is about."""
        if not self.enabled:
            return
        now = now or datetime.now(timezone.utc)
        with self._lock:
            try:
                state = self._read()
                for job, problem in problems.items():
                    try:
                        self._report(state, job, problem, now)
                    except Exception as exc:  # not marked as sent, so the next check tries again
                        logger.error("Alert about %s not sent: %s", job, exc)
                self.state_path.parent.mkdir(parents=True, exist_ok=True)
                self.state_path.write_text(state.model_dump_json(), encoding="utf-8")
            except Exception as exc:
                logger.error("Alerts not checked: %s", exc)

    def _read(self) -> AlertState:
        if not self.state_path.exists():
            return AlertState()
        return AlertState.model_validate_json(self.state_path.read_text(encoding="utf-8"))

    def _report(self, state: AlertState, job: str, problem: Optional[str], now: datetime) -> None:
        failure = state.failing.get(job)
        if problem is None:
            if failure is not None:
                self.send(f"Grocery Planner: {job} works again", f"It had been failing since {_when(failure.since)}.")
                del state.failing[job]
            return
        if failure is not None and now - failure.last_sent < REMIND_AFTER:
            return
        since = failure.since if failure else now
        subject = f"Grocery Planner: {job} {'is still failing' if failure else 'failed'}"
        body = (
            f"Failing since: {_when(since)}\nReason: {problem}\n\n"
            "The app keeps trying by itself and keeps the last good data meanwhile. "
            "You get one reminder a day while this lasts, and an email when it works again."
        )
        self.send(subject, body)
        state.failing[job] = Failure(since=since, last_sent=now)


def _when(moment: datetime) -> str:
    return f"{moment.astimezone(timezone.utc):%d %b %Y, %H:%M} UTC"


def price_problems(prices: StorePriceService) -> Problems:
    """A store counts as working only once its prices really are fresh, not merely after a restart."""
    stamps = prices.fetched_at()
    recent = datetime.now(timezone.utc) - timedelta(hours=24)
    problems: Problems = {}
    for store, name in STORE_NAMES.items():
        job = f"{name} price refresh"
        if store in prices.last_errors:
            problems[job] = prices.last_errors[store]
        elif store in stamps and stamps[store] >= recent:
            problems[job] = None
    return problems


def import_problems(status: ImportStatus) -> Problems:
    return {
        f"{STORE_NAMES[store]} product import": None if last.ok else last.error or "unknown error"
        for store, last in status.stores.items()
        if last.ok is not None
    }


def backup_problems(status: BackupStatus) -> Problems:
    if status.ok is None:
        return {}
    return {"backup": None if status.ok else status.message or "unknown error"}
