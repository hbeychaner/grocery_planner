"""Weekly CLI routine to check prices across all tracked groceries and store unit-price history.

The app runs the same check daily; this is for running it by hand.

Usage:
    ./.venv/bin/python -m scripts.run_weekly_check
    ./.venv/bin/python -m scripts.run_weekly_check --limit 10
"""

import argparse
import asyncio
import logging

from app.api.deps import (
    get_kosik_client,
    get_monitoring_service,
    get_ollama_service,
    get_price_history_service,
    get_rohlik_client,
    get_tracker_runner,
    get_translation_cache,
)

logging.basicConfig(
    level=logging.INFO,
    format="%(asctime)s [%(levelname)s] %(name)s: %(message)s",
)
logger = logging.getLogger(__name__)


async def main(limit: int | None = None) -> None:
    history = get_price_history_service()
    runner = get_tracker_runner()

    try:
        logger.info("Starting weekly grocery price check...")
        result = await runner.run(limit=limit)
        logger.info(
            "Weekly price check complete: %d/%d succeeded (%d failed), %d snapshots recorded in %.2fs",
            result.succeeded,
            result.total_items,
            result.failed,
            result.snapshots_recorded,
            result.duration_seconds,
        )
    finally:
        await get_rohlik_client().close()
        await get_kosik_client().close()
        await get_ollama_service().close()
        get_translation_cache().close()
        history.close()
        get_monitoring_service().shutdown()


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description="Run weekly grocery price tracking sweep.")
    parser.add_argument("--limit", type=int, default=None, help="Limit number of items checked")
    args = parser.parse_args()
    asyncio.run(main(limit=args.limit))
