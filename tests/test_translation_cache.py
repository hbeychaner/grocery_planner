from pathlib import Path

from app.services.translation_cache import (
    CachedTranslation,
    TranslationCacheService,
)
from app.services.voice_formatter import VoiceResponseFormatter


def test_sqlite_translation_cache_roundtrip() -> None:
    cache = TranslationCacheService(db_path=Path(":memory:"))
    record = CachedTranslation(
        normalized_term="sourdough bread",
        source_lang="en",
        target_lang="cs",
        translated_term="kváskový chléb",
        category="bakery",
        labels={"en": ["sourdough"], "cs": ["kváskový"]},
        synonyms={"cs": ["kváskový chleba"]},
        is_compound=True,
        source="ollama",
    )
    cache.upsert(record)

    hit = cache.get("Sourdough  Bread", target_lang="cs")
    assert hit is not None
    assert hit.translated_term == "kváskový chléb"
    assert hit.labels["cs"] == ["kváskový"]
    assert hit.is_compound is True
    assert hit.hit_count == 2
    cache.close()


def test_voice_formatter_czech_no_english_mixing(
    sample_rohlik_butter,
    sample_kosik_butter,
) -> None:
    from app.models.comparison import MatchedProductPair
    from app.models.enums import PriceAdvantage, StoreType
    from decimal import Decimal

    pair = MatchedProductPair(
        query="butter",
        query_cs="máslo",
        rohlik_product=sample_rohlik_butter,
        kosik_product=sample_kosik_butter,
        advantage=PriceAdvantage.ROHLIK_CHEAPER,
        cheaper_store=StoreType.ROHLIK,
        price_difference=Decimal("28.00"),
        percentage_savings=Decimal("11.7"),
    )
    formatter = VoiceResponseFormatter()
    summaries = formatter.format_by_language(
        pair, translations={"en": "butter", "cs": "máslo"}, fallback_query="butter"
    )
    assert "butter" in summaries["en"].lower()
    assert "butter" not in summaries["cs"].lower()
    assert "máslo" in summaries["cs"].lower()
