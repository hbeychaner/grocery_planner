"""Price comparison between the two stores, over products of a known type."""

import asyncio
import logging
from decimal import Decimal
from pathlib import Path
from typing import List, Optional, Sequence

import yaml

from app.clients.base import BaseStoreClient
from app.core.config import settings
from app.models.comparison import (
    BasketComparisonItem,
    BasketComparisonResponse,
    ComparisonResponse,
    MatchedProductPair,
)
from app.models.enums import PriceAdvantage, StoreType
from app.models.product import FoundProduct, StoreProduct
from app.models.staples import StapleDefinition, StaplesCatalog
from app.services.product_search import ProductSearchService, SearchResult, base_unit
from app.services.store_prices import StorePriceService
from app.services.translation_cache import TranslationCacheService
from app.services.voice_formatter import VoiceResponseFormatter

logger = logging.getLogger(__name__)

DEFAULT_LIMIT = 10


def compare_products(query: str, query_cs: str, rohlik: StoreProduct, kosik: StoreProduct) -> MatchedProductPair:
    """Compare two products per kilogram, litre or piece, or by pack if their units differ."""
    if rohlik.unit_price and kosik.unit_price and base_unit(rohlik) == base_unit(kosik):
        r_price, k_price = rohlik.unit_price, kosik.unit_price
    else:
        r_price, k_price = rohlik.price, kosik.price
    difference = abs(r_price - k_price)
    dearer = max(r_price, k_price)
    pair = MatchedProductPair(
        query=query,
        query_cs=query_cs,
        rohlik_product=rohlik,
        kosik_product=kosik,
        advantage=PriceAdvantage.TIED,
        price_difference=difference,
        percentage_savings=Decimal(round(difference / dearer * 100, 1)) if dearer else Decimal("0.0"),
    )
    if r_price < k_price:
        pair.advantage, pair.cheaper_store = PriceAdvantage.ROHLIK_CHEAPER, StoreType.ROHLIK
    elif k_price < r_price:
        pair.advantage, pair.cheaper_store = PriceAdvantage.KOSIK_CHEAPER, StoreType.KOSIK
    return pair


def best_pair(query: str, query_cs: str, found: SearchResult) -> Optional[MatchedProductPair]:
    """The best value at each store."""
    choices = found.headline
    if not choices:
        return None
    rohlik = next((p for p in choices if p.store == StoreType.ROHLIK), None)
    kosik = next((p for p in choices if p.store == StoreType.KOSIK), None)
    if rohlik and kosik:
        return compare_products(query, query_cs, rohlik, kosik)
    return MatchedProductPair(
        query=query,
        query_cs=query_cs,
        rohlik_product=rohlik,
        kosik_product=kosik,
        advantage=PriceAdvantage.ROHLIK_CHEAPER if rohlik else PriceAdvantage.KOSIK_CHEAPER,
        cheaper_store=StoreType.ROHLIK if rohlik else StoreType.KOSIK,
    )


class PriceComparisonService:
    """Compares prices from the catalog. Only an unknown query is sent to the stores' own search."""

    def __init__(
        self,
        search: ProductSearchService,
        prices: StorePriceService,
        translations: TranslationCacheService,
        rohlik_client: BaseStoreClient,
        kosik_client: BaseStoreClient,
        voice_formatter: Optional[VoiceResponseFormatter] = None,
        staples_path: Optional[Path] = None,
    ) -> None:
        self.search = search
        self.prices = prices
        self.translations = translations
        self.rohlik = rohlik_client
        self.kosik = kosik_client
        self.formatter = voice_formatter or VoiceResponseFormatter()
        self.staples_path = staples_path or settings.staples_config_path

    def get_all_staples(self) -> List[StapleDefinition]:
        """Return the configured staple items."""
        with open(self.staples_path, encoding="utf-8") as f:
            return StaplesCatalog.model_validate(yaml.safe_load(f)).staples

    def czech_term(self, query: str) -> str:
        """The stored Czech term for a query, or the query itself. Never guesses."""
        stored = self.translations.get(query)
        return stored.translated_term if stored else query

    async def compare_single_item(
        self, query: str, filters: Optional[Sequence[str]] = None, limit: int = DEFAULT_LIMIT
    ) -> ComparisonResponse:
        """Compare one grocery item between the stores."""
        query = query.strip()
        term_cs = self.czech_term(query)
        found = await asyncio.to_thread(self.search.search, query, filters)
        if found.type is None:
            return await self._text_matches(query, term_cs, limit)

        pair = best_pair(query, term_cs, found)
        stamps = self.prices.fetched_at()
        rohlik, kosik = found.at(StoreType.ROHLIK), found.at(StoreType.KOSIK)
        voice = self.formatter.format_by_language(pair, {"en": query, "cs": term_cs}, query)
        return ComparisonResponse(
            query=query,
            query_translated=term_cs,
            advantage=pair.advantage if pair else PriceAdvantage.UNAVAILABLE,
            cheapest_store=pair.cheaper_store if pair else None,
            price_difference=pair.price_difference if pair else Decimal("0.00"),
            percentage_savings=pair.percentage_savings if pair else Decimal("0.0"),
            voice_summary_en=voice["en"],
            voice_summary_cs=voice["cs"],
            voice_summaries=voice,
            primary_pair=pair,
            all_pairs=[pair] if pair else [],
            verified=True,
            product_type=found.type,
            filters=found.filters,
            facets=found.facets,
            rohlik_ranked=rohlik[:limit],
            kosik_ranked=kosik[:limit],
            rohlik_total=len(rohlik),
            kosik_total=len(kosik),
            prices_updated_at=min(stamps.values()) if stamps else None,
            translations={"en": query, "cs": term_cs},
        )

    async def _text_matches(self, query: str, term_cs: str, limit: int) -> ComparisonResponse:
        """What the stores' own search returns, in their order. Nothing here says what the products are."""
        results = await asyncio.gather(
            self.rohlik.search(term_cs, limit=limit), self.kosik.search(term_cs, limit=limit), return_exceptions=True
        )
        lists: List[List[FoundProduct]] = []
        for result in results:
            if isinstance(result, BaseException):
                logger.warning("Store search failed for '%s': %s", term_cs, result)
                result = []
            lists.append([FoundProduct(**p.model_dump()) for p in result])
        rohlik, kosik = lists
        voice = self.formatter.format_unverified(query, term_cs)
        return ComparisonResponse(
            query=query,
            query_translated=term_cs,
            advantage=PriceAdvantage.UNAVAILABLE,
            voice_summary_en=voice["en"],
            voice_summary_cs=voice["cs"],
            voice_summaries=voice,
            rohlik_ranked=rohlik,
            kosik_ranked=kosik,
            rohlik_total=len(rohlik),
            kosik_total=len(kosik),
            translations={"en": query, "cs": term_cs},
        )

    async def compare_basket(self, items: List[BasketComparisonItem]) -> BasketComparisonResponse:
        """Compare a multi-item grocery basket across both stores."""
        pairs: List[MatchedProductPair] = []
        total_rohlik = Decimal("0.00")
        total_kosik = Decimal("0.00")

        # Compare items concurrently
        tasks = [self.compare_single_item(item.query) for item in items]
        results = await asyncio.gather(*tasks, return_exceptions=True)

        for item, res in zip(items, results):
            if isinstance(res, ComparisonResponse) and res.primary_pair:
                pair = res.primary_pair
                pairs.append(pair)
                qty = Decimal(item.quantity)
                if pair.rohlik_product:
                    total_rohlik += pair.rohlik_product.price * qty
                if pair.kosik_product:
                    total_kosik += pair.kosik_product.price * qty

        if total_rohlik == total_kosik:
            advantage = PriceAdvantage.TIED
            cheapest_store = None
            diff = Decimal("0.00")
            pct = Decimal("0.0")
            summary = f"Both stores have identical basket total: {total_rohlik:.2f} CZK."
        elif total_rohlik < total_kosik:
            advantage = PriceAdvantage.ROHLIK_CHEAPER
            cheapest_store = StoreType.ROHLIK
            diff = total_kosik - total_rohlik
            pct = Decimal(round((diff / total_kosik) * 100, 1)) if total_kosik > 0 else Decimal("0.0")
            summary = (
                f"Rohlik is cheaper for your basket at {total_rohlik:.2f} CZK "
                f"compared to {total_kosik:.2f} CZK on Kosik, saving you {diff:.2f} CZK ({pct}%)."
            )
        else:
            advantage = PriceAdvantage.KOSIK_CHEAPER
            cheapest_store = StoreType.KOSIK
            diff = total_rohlik - total_kosik
            pct = Decimal(round((diff / total_rohlik) * 100, 1)) if total_rohlik > 0 else Decimal("0.0")
            summary = (
                f"Kosik is cheaper for your basket at {total_kosik:.2f} CZK "
                f"compared to {total_rohlik:.2f} CZK on Rohlik, saving you {diff:.2f} CZK ({pct}%)."
            )

        return BasketComparisonResponse(
            total_rohlik=total_rohlik,
            total_kosik=total_kosik,
            advantage=advantage,
            cheapest_store=cheapest_store,
            savings=diff,
            percentage_savings=pct,
            voice_summary_en=summary,
            items=pairs,
        )
