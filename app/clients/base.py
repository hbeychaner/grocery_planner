from abc import ABC, abstractmethod
from decimal import Decimal
import re
import time
from typing import Dict, List, Optional, Tuple
from app.models.enums import StoreType, UnitType
from app.models.product import StoreProduct


class StoreSearchCache:
    """In-memory 24-hour TTL cache for exact store search queries."""

    def __init__(self, ttl_seconds: int = 86400, max_entries: int = 2000) -> None:
        self.ttl_seconds = ttl_seconds
        self.max_entries = max_entries
        self._entries: Dict[str, Tuple[float, int, List[StoreProduct]]] = {}

    @staticmethod
    def _normalize_query(query: str) -> str:
        return " ".join(query.strip().lower().split())

    def get(self, query: str, limit: int) -> Optional[List[StoreProduct]]:
        """Return cached products for query if fresh and covering at least `limit`."""
        if self.ttl_seconds <= 0:
            return None
        key = self._normalize_query(query)
        entry = self._entries.get(key)
        if not entry:
            return None
        expires_at, cached_limit, products = entry
        if time.monotonic() >= expires_at:
            self._entries.pop(key, None)
            return None
        if cached_limit < limit and len(products) >= cached_limit:
            return None
        return list(products[:limit])

    def set(self, query: str, limit: int, products: List[StoreProduct]) -> None:
        """Cache non-empty search results for `ttl_seconds`."""
        if self.ttl_seconds <= 0 or not products:
            return
        if len(self._entries) >= self.max_entries:
            self._entries.clear()
        key = self._normalize_query(query)
        self._entries[key] = (time.monotonic() + self.ttl_seconds, limit, list(products))


_LAUNDRY_RE = re.compile(
    r"prac[ií]|pran[ií]|aviv[aá][zž]|persil|ariel|coccolino|lenor|perwoll|woolite|lovela|savo\s+prac",
    re.IGNORECASE,
)


def parse_unit_string(unit_str: str) -> UnitType:
    """Map raw store unit text to a standardized UnitType enum."""
    cleaned = unit_str.strip().lower()
    if any(tok in cleaned for tok in ("dávk", "davk", "wash", "dose", "praní", "prani")):
        return UnitType.WASH
    if "kg" in cleaned or "kilo" in cleaned:
        return UnitType.KILOGRAM
    if "ml" in cleaned:
        return UnitType.MILLILITER
    if "g" in cleaned or "gram" in cleaned:
        return UnitType.GRAM
    if "l" in cleaned or "litr" in cleaned:
        return UnitType.LITER
    if "ks" in cleaned or "kus" in cleaned or "pc" in cleaned:
        return UnitType.PIECE
    return UnitType.UNKNOWN


def normalize_detergent_wash_unit(
    name: str,
    price: Decimal,
    unit_type: UnitType,
    unit_price: Optional[Decimal],
) -> UnitType:
    """Detect laundry detergents whose store unit_price is per wash/dose despite a kg/l pack label."""
    if unit_type not in (UnitType.KILOGRAM, UnitType.LITER, UnitType.GRAM, UnitType.MILLILITER):
        return unit_type
    if unit_price is None or unit_price <= 0 or price <= 0:
        return unit_type
    if not _LAUNDRY_RE.search(name):
        return unit_type

    match = re.search(r"(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", name.lower())
    if not match:
        return unit_type
    qty = Decimal(match.group(1).replace(",", "."))
    unit = match.group(2)
    if qty <= 0:
        return unit_type
    base_qty = qty / Decimal("1000") if unit in ("g", "ml") else qty
    if base_qty <= 0:
        return unit_type
    implied_per_base = price / base_qty
    # If the true per-kg/l price is >3x higher than the reported unit_price, the unit_price is per wash/dose
    if implied_per_base > unit_price * Decimal("3"):
        return UnitType.WASH
    return unit_type


def normalize_piece_unit_price(
    name: str,
    textual_amount: str,
    price: Decimal,
    unit_type: UnitType,
    unit_price: Optional[Decimal],
) -> Tuple[UnitType, Optional[Decimal]]:
    """Convert piece-priced produce/goods to per-kg or per-l when approximate weight/volume is present."""
    if unit_type not in (UnitType.PIECE, UnitType.UNKNOWN) or price <= 0:
        return unit_type, unit_price

    haystack = f"{name} {textual_amount}".lower()
    # Match e.g. "(cca 260 g)", "cca 900g", "500 ml", "1,5 l", "0.5 kg"
    match = re.search(r"(?:cca\s*)?(\d+(?:[.,]\d+)?)\s*(kg|g|ml|l)\b", haystack)
    if not match:
        return unit_type, unit_price

    qty = Decimal(match.group(1).replace(",", "."))
    unit = match.group(2)
    if qty <= 0:
        return unit_type, unit_price

    if unit == "g":
        kg = qty / Decimal("1000")
        return UnitType.KILOGRAM, round(price / kg, 2)
    if unit == "kg":
        return UnitType.KILOGRAM, round(price / qty, 2)
    if unit == "ml":
        liters = qty / Decimal("1000")
        return UnitType.LITER, round(price / liters, 2)
    if unit == "l":
        return UnitType.LITER, round(price / qty, 2)
    return unit_type, unit_price


class BaseStoreClient(ABC):
    """Abstract base class for grocery store clients."""

    @property
    @abstractmethod
    def store_type(self) -> StoreType:
        """Return the store identifier."""
        raise NotImplementedError

    @abstractmethod
    async def search(self, query: str, limit: int = 5) -> List[StoreProduct]:
        """Search products on the store and return normalized StoreProduct list.
        
        Args:
            query: Product search query string in Czech.
            limit: Maximum number of products to return.
        """
        raise NotImplementedError

    @abstractmethod
    async def get_by_id(self, product_id: str) -> Optional[StoreProduct]:
        """Fetch details of a single product by store product id."""
        raise NotImplementedError

    @abstractmethod
    async def health_check(self) -> bool:
        """Verify store availability."""
        raise NotImplementedError

    @abstractmethod
    async def close(self) -> None:
        """Clean up underlying HTTP sessions or resources."""
        raise NotImplementedError
