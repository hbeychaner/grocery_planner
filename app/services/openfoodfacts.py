"""Open Food Facts CC-BY-SA product image lookup by EAN barcode with in-memory TTL caching."""

from __future__ import annotations

import logging
import time
from typing import Dict, Iterable, List, Optional, Tuple

import httpx

logger = logging.getLogger(__name__)

OFF_SEARCH_URL = "https://world.openfoodfacts.org/api/v2/search"
_CACHE_TTL_SECONDS = 86400  # 24 hours
_MAX_CACHE_SIZE = 5000
_BATCH_SIZE = 50


class OpenFoodFactsImageService:
    """Batch-resolves CC-BY-SA product thumbnail URLs from Open Food Facts by EAN."""

    def __init__(self, timeout: float = 2.5, ttl_seconds: int = _CACHE_TTL_SECONDS) -> None:
        self.timeout = timeout
        self.ttl_seconds = ttl_seconds
        self._cache: Dict[str, Tuple[float, Optional[str]]] = {}

    def _get_cached(self, ean: str, now: float) -> Tuple[bool, Optional[str]]:
        entry = self._cache.get(ean)
        if entry is None:
            return False, None
        expires_at, url = entry
        if now >= expires_at:
            self._cache.pop(ean, None)
            return False, None
        return True, url

    def _set_cached(self, ean: str, url: Optional[str], now: float) -> None:
        if len(self._cache) >= _MAX_CACHE_SIZE:
            self._cache.clear()
        self._cache[ean] = (now + self.ttl_seconds, url)

    async def lookup_many(self, eans: Iterable[Optional[str]]) -> Dict[str, str]:
        """Return `{ean: image_url}` for EANs that have an Open Food Facts front thumbnail."""
        now = time.monotonic()
        clean_eans = list(dict.fromkeys(e.strip() for e in eans if e and e.strip().isdigit()))
        if not clean_eans:
            return {}

        result: Dict[str, str] = {}
        missing: List[str] = []
        for ean in clean_eans:
            hit, url = self._get_cached(ean, now)
            if hit:
                if url:
                    result[ean] = url
            else:
                missing.append(ean)

        if not missing:
            return result

        try:
            async with httpx.AsyncClient(
                timeout=self.timeout,
                headers={"User-Agent": "PragueGroceries/1.0 (+https://praguegroceries.travel-acorn.com)"},
            ) as client:
                for i in range(0, len(missing), _BATCH_SIZE):
                    batch = missing[i : i + _BATCH_SIZE]
                    resp = await client.get(
                        OFF_SEARCH_URL,
                        params={
                            "code": ",".join(batch),
                            "fields": "code,image_front_small_url,image_front_thumb_url",
                            "page_size": len(batch),
                        },
                    )
                    if resp.status_code != 200:
                        continue
                    found_by_code: Dict[str, Optional[str]] = {}
                    for prod in resp.json().get("products") or []:
                        code = str(prod.get("code") or "").strip()
                        img = prod.get("image_front_small_url") or prod.get("image_front_thumb_url")
                        if code and isinstance(img, str) and img.startswith("https://"):
                            found_by_code[code] = img
                    for code in batch:
                        img = found_by_code.get(code)
                        self._set_cached(code, img, now)
                        if img:
                            result[code] = img
        except Exception as exc:
            logger.debug("Open Food Facts image lookup skipped: %s", exc)

        return result


_off_image_service = OpenFoodFactsImageService()


def get_off_image_service() -> OpenFoodFactsImageService:
    """Return the shared Open Food Facts image lookup service."""
    return _off_image_service
