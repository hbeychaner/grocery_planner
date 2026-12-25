"""Searches worth offering as a tap: every known product type and every tracked item."""

import re
from functools import lru_cache
from typing import Dict, List, Set, Tuple

import yaml
from pydantic import BaseModel

from app.core.config import settings
from app.services.product_typing import Rules, default_rules, normalize, resolve_query

MAX_RELATED = 12


class Suggestion(BaseModel):
    """A search the app understands. ``words`` are its other names, for matching what is typed."""

    en: str
    cs: str
    words: List[str]
    tracked: bool = False


Meaning = Tuple[str, Tuple[str, ...]]


def _build(rules: Rules) -> Dict[Meaning, Suggestion]:
    found: Dict[Meaning, Suggestion] = {}
    tracked = yaml.safe_load(settings.tracked_groceries_config_path.read_text(encoding="utf-8"))["groceries"]
    for item in tracked:
        resolved = resolve_query(item["query"], rules)
        if resolved.type is None:
            continue
        cs = item.get("query_cs") or item["query"]
        meaning = (resolved.type, tuple(sorted(resolved.filters)))
        # Only a term the search reads the same way may be offered in its place
        if resolve_query(cs, rules).type != resolved.type:
            cs = item["query"]
        found.setdefault(meaning, Suggestion(en=item["query"], cs=cs, words=[], tracked=True))
    for name, spec in [*rules.groups.items(), *rules.types.items()]:
        aliases = spec["aliases"]
        entry = found.setdefault((name, ()), Suggestion(en=aliases[0], cs=aliases[-1], words=[]))
        entry.words = [normalize(a) for a in aliases]
    for entry in found.values():
        entry.words = sorted({*entry.words, normalize(entry.en), normalize(entry.cs)})
    return found


@lru_cache(maxsize=1)
def _suggestions() -> Dict[Meaning, Suggestion]:
    return _build(default_rules())


def all_suggestions() -> List[Suggestion]:
    return list(_suggestions().values())


def kinds(product_type: str) -> List[Suggestion]:
    """What a broad search such as "cheese" can be narrowed to. Empty for a single type."""
    known = _suggestions()
    members = default_rules().groups.get(product_type, {}).get("types", [])
    return [known[name, ()] for name in members if (name, ()) in known and not name.startswith("other_")]


def related(product_type: str) -> List[Suggestion]:
    """Other searches near this one: the group it is in and its members, and products named after it."""
    rules, known = default_rules(), _suggestions()
    names: List[str] = []
    for group, spec in rules.groups.items():
        if product_type in spec["types"]:
            names += [group, *spec["types"]]
    own = {normalize(a) for a in (rules.types.get(product_type) or rules.groups[product_type])["aliases"]}
    names += [
        name
        for (name, filters), entry in known.items()
        if not filters and any(re.search(rf"\b{re.escape(word)}\b", normalize(entry.en)) for word in own)
    ]
    seen: Set[str] = {product_type, *rules.groups.get(product_type, {}).get("types", [])}
    result: List[Suggestion] = []
    for name in names:
        if name not in seen and (name, ()) in known:
            seen.add(name)
            result.append(known[name, ()])
    return result[:MAX_RELATED]
