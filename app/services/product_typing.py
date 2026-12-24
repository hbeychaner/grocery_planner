"""Deterministic product typing from store metadata, and search query resolution.

The rules live in ``config/product_types.yaml``. Nothing here calls a model: a
product no rule covers is sent to review rather than guessed.
"""

import hashlib
import re
import unicodedata
from functools import lru_cache
from pathlib import Path
from typing import Any, Collection, Dict, List, Mapping, Optional

import yaml
from pydantic import BaseModel, Field

from app.core.config import settings

RULES_PATH = settings.base_dir / "config" / "product_types.yaml"
OVERRIDES_PATH = settings.base_dir / "config" / "product_overrides.yaml"

AUTOMATIC = "automatic"
NEEDS_REVIEW = "needs_review"
NOT_TRACKED = "not_tracked"
MANUAL = "manual"

# Words that mean a fruit is not the only ingredient
_NOT_PLAIN_FRUIT = re.compile(r"cukr|sirup|olej|mlek|jogurt|cokolad|mouk|smetan|\bsul\b")
# Drying concentrates sugar and a little oil stops sticking, so those do not disqualify dried fruit
_DRIED = re.compile(r"susen|lyofil|mrazem|proslazen|kandovan")
_NOT_DRIED_FRUIT = re.compile(r"mlek|jogurt|cokolad|mouk|smetan")
_ADDED_SUGAR = re.compile(r"cukr(?!y)|sirup|\bmed\b|glukoz")
# "No added sugar" and notes about natural sugar crystals are not ingredients
_SUGAR_NOTES = re.compile(r"\([^)]*bez pridan\w* cukr[^)]*\)|bez pridan\w* cukr\w*|[^.]*krystalk[^.]*")
# Citric acid and lemon juice are additives, not fruit in a mix
_ACIDIFIERS = re.compile(r"kyselin\w* citron\w*|citron\w* (kyselin|stav)\w*")
# "May contain traces of milk" is an allergen warning, not an ingredient
_ALLERGEN_WARNING = re.compile(r"(vyrobek )?(muze obsahovat|obsahuje stopy|muze se vyskyt).*")


class Classification(BaseModel):
    """What a product is, and why."""

    type: Optional[str] = None
    status: str = NEEDS_REVIEW
    reason: str = ""
    evidence: Dict[str, str] = Field(default_factory=dict)

    @property
    def labels(self) -> List[str]:
        return sorted(self.evidence)


class ResolvedQuery(BaseModel):
    """A search query mapped to a type and filters."""

    type: Optional[str] = None
    # Every type to show: the type itself, or the members of a group such as "cheese"
    types: List[str] = Field(default_factory=list)
    filters: List[str] = Field(default_factory=list)
    default_filters: List[str] = Field(default_factory=list)


def normalize(text: str) -> str:
    """Lower-case, remove accents and collapse whitespace."""
    decomposed = unicodedata.normalize("NFKD", text.lower())
    return " ".join("".join(c for c in decomposed if not unicodedata.combining(c)).split())


class Rules:
    """A loaded rules file."""

    def __init__(self, path: Path = RULES_PATH, overrides_path: Path = OVERRIDES_PATH) -> None:
        source = path.read_text(encoding="utf-8")
        overrides = overrides_path.read_text(encoding="utf-8")
        self.version = hashlib.sha256((source + overrides).encode("utf-8")).hexdigest()[:12]
        self.overrides: Dict[str, Dict[str, Any]] = yaml.safe_load(overrides) or {}
        data: Dict[str, Any] = yaml.safe_load(source)
        self.fruits: Dict[str, Dict[str, Any]] = data["fruits"]
        self.berry_types: List[str] = data["berry_types"]
        self.types: Dict[str, Dict[str, Any]] = data["types"]
        self.groups: Dict[str, Dict[str, Any]] = data["groups"]
        self.phrases: Dict[str, List[str]] = {normalize(p): v for p, v in data["phrases"].items()}
        self.query_labels: Dict[str, List[str]] = data["query_labels"]
        self.form_labels: List[str] = data["form_labels"]
        self.sections: List[Dict[str, Any]] = data["sections"]
        self.fallback: List[Dict[str, Any]] = data["fallback"]
        self.label_rules: List[Dict[str, Any]] = data["labels"]
        self.flavoured_types: List[str] = data["flavoured_types"]
        self.mixable_types: List[str] = data["mixable_types"]

    def label_fits(self, label: str, product_type: str) -> bool:
        """Whether any rule could put this label on this type. Labels without rules always fit."""
        ruled = [r for r in self.label_rules if r["label"] == label]
        return not ruled or any(product_type in r.get("types", [product_type]) for r in ruled)

    def is_frozen_variant(self, product_type: Optional[str], labels: Collection[str]) -> bool:
        """Whether a price belongs next to the regular one as "frozen". Ice cream has no other form."""
        return "frozen" in labels and not self.types.get(product_type or "", {}).get("always_frozen")

    def fruits_in(self, text: str) -> List[str]:
        return [key for key, fruit in self.fruits.items() if re.search(fruit["pattern"], text)]


@lru_cache(maxsize=1)
def default_rules() -> Rules:
    return Rules()


def _description(product: Mapping[str, Any]) -> str:
    """The store's marketing text, without markup. Only Košík provides one."""
    raw = product.get("raw") or {}
    detail = raw.get("detail") or (raw.get("product") or {}).get("detail") or {}
    blocks = product.get("description") or detail.get("description") or []
    text = blocks if isinstance(blocks, str) else " ".join(str(b.get("value") or "") for b in blocks)
    return normalize(re.sub(r"<[^>]+>", " ", text))


def _rule_matches(
    rule: Mapping[str, Any], name: str, path: str, ingredients: str, description: str, fruits: List[str]
) -> bool:
    if "name" in rule and not re.search(rule["name"], name):
        return False
    if "category" in rule and not re.search(rule["category"], path):
        return False
    if "ingredients" in rule and not re.search(rule["ingredients"], ingredients):
        return False
    if "description" in rule and not re.search(rule["description"], description):
        return False
    return not (rule.get("fruit") and not fruits)


def classify(product: Mapping[str, Any], rules: Optional[Rules] = None) -> Classification:
    """Classify one product from its name, category path, ingredients and store flags."""
    rules = rules or default_rules()
    name = normalize(product.get("name") or "")
    path = normalize(" > ".join(product.get("category") or []))
    ingredients = _ALLERGEN_WARNING.sub("", normalize(product.get("ingredients") or ""))
    description = _description(product)
    name_fruits = rules.fruits_in(name)

    # Collect one answer per matching section
    answers: Dict[Optional[str], str] = {}
    depth = 0
    override = rules.overrides.get(f"{product.get('store')}:{product.get('id')}") or {}
    if "type" in override:
        answers[override["type"]] = f"decided for this product: {override['note']}"
    # A section marked `shelf` decides alone for the shelves it covers; the first in the file wins
    for section in rules.sections:
        if answers or not section.get("shelf"):
            continue
        if not re.search(section["category"], path):
            continue
        for index, rule in enumerate(section["rules"], start=1):
            if _rule_matches(rule, name, path, ingredients, description, name_fruits):
                answers[rule["type"]] = f"{section['name']} rule {index}"
                break
    decided = bool(answers)
    for section in rules.sections:
        if decided or section.get("shelf"):
            continue
        # The most specific shelf decides: "Jams, honey > Honey" is a honey shelf, not a jam shelf
        level = max((path.count(" > ", 0, m.end()) for m in re.finditer(section["category"], path)), default=-1)
        if level < depth:
            continue
        for index, rule in enumerate(section["rules"], start=1):
            if _rule_matches(rule, name, path, ingredients, description, name_fruits):
                if level > depth:
                    answers.clear()
                    depth = level
                answers.setdefault(rule["type"], f"{section['name']} rule {index}")
                break

    if not answers:
        for index, rule in enumerate(rules.fallback, start=1):
            if _rule_matches(rule, name, path, ingredients, description, name_fruits):
                answers[rule["type"]] = f"fallback rule {index}"
                break

    if not answers:
        return Classification(reason="no rule covers this category and name")
    if len(answers) > 1:
        found = ", ".join(f"{t or 'not tracked'} ({why})" for t, why in answers.items())
        return Classification(reason=f"rules disagree: {found}")

    product_type, reason = next(iter(answers.items()))
    fruits = name_fruits
    extra: Dict[str, str] = {}

    if product_type in ("$fruit", "fruit_mix"):
        listed = rules.fruits_in(_ACIDIFIERS.sub("", ingredients))
        everything = [f for f in rules.fruits if f in name_fruits or f in listed]
        is_mix = len(everything) > 1 or bool(re.search(r"\bmix\b|smes|duopack", name))
        if is_mix:
            product_type = "fruit_mix"
            extra["mix"] = "name or ingredients"
            for fruit in everything:
                extra[f"contains:{rules.fruits[fruit]['plural']}"] = "name" if fruit in name_fruits else "ingredients"
        elif len(everything) == 1:
            product_type = rules.fruits[everything[0]]["plural"]
            if product_type not in rules.berry_types:
                return Classification(status=NOT_TRACKED, reason=f"{product_type}: fruit not tracked yet")
            listed_as = _SUGAR_NOTES.sub("", ingredients)
            dried = bool(_DRIED.search(f"{name} {path}"))
            if dried and _ADDED_SUGAR.search(listed_as):
                extra["added_sugar"] = "ingredients"
            if (_NOT_DRIED_FRUIT if dried else _NOT_PLAIN_FRUIT).search(listed_as):
                return Classification(reason=f"looks like {product_type}, but the ingredients are not only fruit")
        elif not ingredients:
            return Classification(reason="no fruit in the name and no ingredient list to check")
        else:
            return Classification(status=NOT_TRACKED, reason="no tracked fruit in name or ingredients")

    if product_type == "$hair_and_body":
        # Both types; the store's own shelf decides which one is primary
        product_type, other = ("shampoo", "body_wash") if "sampon" in path else ("body_wash", "shampoo")
        extra["hair_and_body"] = extra[f"also:{other}"] = "name or description"

    if product_type is None:
        return Classification(status=NOT_TRACKED, reason=reason)

    if product_type in rules.flavoured_types:
        for fruit in fruits:
            extra[f"flavour:{fruit}"] = "name"
        if product_type in rules.mixable_types and len(fruits) > 1:
            extra["mix"] = "name"

    evidence = {**_labels(product_type, product, name, path, ingredients, description, rules), **extra}
    evidence.update({label: "package photo" if "type" not in override else "decided by hand" for label in override.get("labels", [])})
    return Classification(type=product_type, status=AUTOMATIC, reason=reason, evidence=evidence)


def _labels(
    product_type: str,
    product: Mapping[str, Any],
    name: str,
    path: str,
    ingredients: str,
    description: str,
    rules: Rules,
) -> Dict[str, str]:
    found: Dict[str, str] = {}
    flags = set(product.get("flags") or [])
    percentages = [float(v.replace(",", ".")) for v in re.findall(r"(\d+(?:[.,]\d+)?)\s*%", name)]
    for rule in rules.label_rules:
        label = rule["label"]
        if "types" in rule and product_type not in rule["types"]:
            continue
        unless = rule.get("unless") or []
        if label in found or found.keys() & set([unless] if isinstance(unless, str) else unless):
            continue
        if flags.intersection(rule.get("flags", [])):
            found[label] = "store badge"
        elif "category" in rule and re.search(rule["category"], path):
            found[label] = "category"
        elif "name" in rule and re.search(rule["name"], name):
            found[label] = "name"
        elif "ingredients" in rule and re.search(rule["ingredients"], ingredients):
            found[label] = "ingredients"
        elif "description" in rule and re.search(rule["description"], description):
            found[label] = "description"
        elif "fat" in rule and any(rule["fat"][0] <= p <= rule["fat"][1] for p in percentages):
            found[label] = "fat percentage in name"
        elif rule.get("always"):
            found[label] = "product type"
    return found


def _take(phrase: str, text: str) -> Optional[str]:
    """Return ``text`` without ``phrase`` if it appears as whole words, else None."""
    pattern = rf"(?<![\w-]){re.escape(phrase)}(?![\w-])"
    if not re.search(pattern, text):
        return None
    return " ".join(re.sub(pattern, " ", text, count=1).split())


def resolve_query(query: str, rules: Optional[Rules] = None) -> ResolvedQuery:
    """Map a Czech or English search to a type and filters. Leftover words are never ignored."""
    rules = rules or default_rules()
    aliases = {normalize(a): t for t, spec in [*rules.types.items(), *rules.groups.items()] for a in spec["aliases"]}
    known = aliases.keys() | rules.phrases.keys()
    rest = normalize(query)
    filters: List[str] = []

    # A whole-query alias wins, so "dry shampoo" is not read as a "dried" filter
    if rest not in known:
        phrases = sorted(
            ((normalize(p), label) for label, words in rules.query_labels.items() for p in words),
            key=lambda pair: len(pair[0]),
            reverse=True,
        )
        for phrase, label in phrases:
            if rest in known:
                break
            remaining = _take(phrase, rest)
            if remaining is not None:
                rest = remaining
                filters.append(label)

    product_type = aliases.get(rest)
    if rest in rules.phrases:
        product_type, *labels = rules.phrases[rest]
        filters.extend(labels)
    if product_type is None:
        for key, fruit in rules.fruits.items():
            for alias in sorted(map(normalize, fruit["aliases"]), key=len, reverse=True):
                remaining = _take(alias, rest)
                candidate = aliases.get(remaining) if remaining is not None else None
                if candidate in rules.types and rules.types[candidate].get("flavoured"):
                    product_type = candidate
                    filters.append(f"flavour:{key}")
                    break
            if product_type:
                break

    if product_type is None:
        return ResolvedQuery()
    # "White yoghurt" is not a yoghurt filtered by wine colour: treat it as not understood
    shown = rules.groups[product_type]["types"] if product_type in rules.groups else [product_type]
    if any(not any(rules.label_fits(label, t) for t in shown) for label in filters):
        return ResolvedQuery()
    default = (rules.types.get(product_type) or rules.groups.get(product_type) or {}).get("default")
    wants_form = any(f in rules.form_labels for f in filters)
    return ResolvedQuery(
        type=product_type, types=shown, filters=filters, default_filters=[default] if default and not wants_form else []
    )
