"""What product types and labels are called on screen."""

from functools import lru_cache
from pathlib import Path
from typing import Dict

import yaml

from app.core.config import settings

LABEL_NAMES_PATH = settings.base_dir / "config" / "label_names.yaml"
TYPE_NAMES_PATH = settings.base_dir / "config" / "type_names.yaml"

# Labels that need a word in front of them when shown on their own
_PREFIXES = {
    "flavour": ("Flavour", "Příchuť"),
    "contains": ("Contains", "Obsahuje"),
    "also": ("Also", "Zároveň"),
    "brand": ("Brand", "Značka"),
}


@lru_cache(maxsize=2)
def _names(path: Path) -> Dict[str, Dict[str, str]]:
    names: Dict[str, Dict[str, str]] = yaml.safe_load(path.read_text(encoding="utf-8"))
    return names


def _name(names: Dict[str, Dict[str, str]], key: str, language: str) -> str:
    """English falls back to the key itself, Czech to English."""
    found = names.get(key, {})
    english = found.get("en") or key.split(":")[-1].replace("_", " ")
    return english if language == "en" else found.get("cs") or english


def type_name(product_type: str, language: str) -> str:
    return _name(_names(TYPE_NAMES_PATH), product_type, language)


def label_name(label: str, language: str) -> str:
    kind, _, value = label.partition(":")
    if kind in ("contains", "also"):  # Their values are product types
        return type_name(value, language)
    return _name(_names(LABEL_NAMES_PATH), label, language)


def full_label_name(label: str, language: str) -> str:
    """The label's name with its kind, such as "Flavour: strawberry"."""
    name = label_name(label, language)
    prefix = _PREFIXES.get(label.partition(":")[0]) if ":" in label else None
    return f"{prefix[0 if language == 'en' else 1]}: {name}" if prefix else name
