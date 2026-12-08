"""Product registry: resolves a user-supplied product name to label thresholds.

Thresholds come from data/products.json. Each threshold cites the document chunk
it was taken from. A null label threshold falls back to general extension
guidance and is marked origin="general" so the answer can say so honestly.
An unknown product is never given invented limits.
"""
import json
import re
from functools import lru_cache

from .config import PRODUCTS_FILE

FACTORS = [
    "wind_min_mph",
    "wind_max_mph",
    "gust_max_mph",
    "temp_max_f",
    "temp_min_f",
    "rh_min_pct",
    "rain_free_hours",
]


@lru_cache(maxsize=1)
def load_registry() -> dict:
    with open(PRODUCTS_FILE, encoding="utf-8") as f:
        return json.load(f)


def _norm(s: str) -> str:
    return re.sub(r"[^a-z0-9áéíóúñ]+", " ", (s or "").lower()).strip()


def resolve_product(name: str | None) -> str | None:
    """Return the registry key for a product name/alias, or None if unknown."""
    if not name:
        return None
    reg = load_registry()["products"]
    q = _norm(name)
    if not q or q in {"unknown", "none", "not sure", "n a"}:
        return None
    if q.replace(" ", "_") in reg:
        return q.replace(" ", "_")
    # exact alias match first, then substring either way
    for key, p in reg.items():
        names = [_norm(a) for a in p.get("aliases", [])] + [_norm(p.get("name", "")), _norm(key)]
        if q in names:
            return key
    for key, p in reg.items():
        names = [_norm(a) for a in p.get("aliases", [])] + [_norm(key)]
        if any(a and (a in q or (len(q) >= 4 and q in a)) for a in names):
            return key
    return None


def list_products() -> list[dict]:
    reg = load_registry()["products"]
    return [{"key": k, "name": p["name"], "type": p.get("type", "")} for k, p in reg.items()]


def resolve_thresholds(product_key: str | None) -> dict:
    """Merge label thresholds over general defaults.

    Returns {"product_known": bool, "product": {...} | None,
             "thresholds": {factor: {"value", "source", "origin"}}}
    """
    reg = load_registry()
    defaults = reg.get("general_defaults", {})
    product = reg["products"].get(product_key) if product_key else None
    out = {}
    for factor in FACTORS:
        label_t = (product or {}).get("thresholds", {}).get(factor) if product else None
        if label_t and label_t.get("value") is not None:
            origin = "label_advisory" if label_t.get("advisory") else "label"
            out[factor] = {"value": label_t["value"], "source": label_t.get("source"), "origin": origin}
        elif defaults.get(factor):
            d = defaults[factor]
            out[factor] = {"value": d["value"], "source": d.get("source"), "origin": "general"}
    rain_prob = defaults.get("rain_prob_threshold_pct", {"value": 40, "source": None})
    out["rain_prob_threshold_pct"] = {
        "value": rain_prob["value"], "source": rain_prob.get("source"), "origin": "general"}
    return {
        "product_known": product is not None,
        "product_key": product_key if product else None,
        "product": product,
        "thresholds": out,
    }
