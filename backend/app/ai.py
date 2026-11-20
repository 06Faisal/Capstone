"""Asks Google Gemini what a product typed in for the first time is like: does it smell strongly, absorb smells,
give off or suffer from ripening gas, is it raw meat or fish, eaten without cooking, or a medicine.

One question per new product, remembered in the database. Without GEMINI_API_KEY, offline, over the monthly
allowance, or if the answer is unusable, the usual properties of the product's kind are suggested instead.
The office always sees the suggestion and can change it before saving.
"""
import datetime as dt
import json
import logging

import httpx

from . import catalogue, config, geo
from .models import Traits, TraitsSuggestion
from .store import Store

log = logging.getLogger("coldchain.ai")
FIELDS = list(Traits.model_fields)

PROMPT = """You help plan refrigerated deliveries in India. For the product below, answer each question with true or false.
strong_odour: does it give off a strong smell that other food can pick up?
absorbs_odour: does it easily pick up smells from other food (for example milk, butter, eggs, ice cream)?
ethylene_producer: does it give off ethylene ripening gas in useful amounts (for example apples, bananas, mangoes)?
ethylene_sensitive: is it spoiled by ethylene (for example leafy greens, broccoli, cucumbers)?
raw_meat_or_fish: is it raw meat, poultry, fish or seafood?
ready_to_eat: is it usually eaten without cooking, so it must not touch raw meat or fish?
medicine: is it a vaccine, medicine or other pharmaceutical?
Product: {name}
Kind of product: {category}"""


def _default(category: str) -> TraitsSuggestion:
    return TraitsSuggestion(**catalogue.DEFAULT_TRAITS.get(category, Traits()).model_dump(), source="default")


def suggest(name: str, category: str, store: Store) -> TraitsSuggestion:
    key = f"traits:{name.strip().lower()}:{category}"
    hit = store.cache_get(key)
    if hit:
        return TraitsSuggestion(**hit, source="ai")
    if not (config.GEMINI_API_KEY and config.USE_ONLINE_SERVICES) or not geo._within_budget():
        return _default(category)
    if not store.spend(f"gemini-calls:{dt.date.today():%Y-%m}", 1, config.GEMINI_MONTHLY_CALLS):
        log.warning("Gemini skipped: this month's allowance of %s questions is used up", config.GEMINI_MONTHLY_CALLS)
        return _default(category)
    body = {"contents": [{"parts": [{"text": PROMPT.format(name=name.strip(), category=category)}]}],
            "generationConfig": {"temperature": 0, "responseMimeType": "application/json",
                                 "responseSchema": {"type": "OBJECT", "properties": {f: {"type": "BOOLEAN"} for f in FIELDS}, "required": FIELDS}}}
    try:
        r = httpx.post(config.GEMINI_URL.format(model=config.GEMINI_MODEL), json=body, timeout=20, follow_redirects=False,
                       headers={"x-goog-api-key": config.GEMINI_API_KEY})
        if r.status_code != 200:
            log.warning("Gemini refused the question with status %s", r.status_code)  # never the answer's text or the key
            return _default(category)
        answer = json.loads(r.json()["candidates"][0]["content"]["parts"][0]["text"])
        traits = {f: answer[f] for f in FIELDS}
        if not all(isinstance(v, bool) for v in traits.values()):
            return _default(category)
    except (httpx.HTTPError, ValueError, KeyError, IndexError, TypeError):
        return _default(category)
    store.cache_put(key, traits)
    return TraitsSuggestion(**traits, source="ai")
