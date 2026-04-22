"""
Google Places API enrichment.

Flow per gym:
  1. Find Place  → get place_id (matched by name similarity + distance)
  2. Place Details → phone, website, hours, rating, address
  3. Merge into existing Gym (never overwrites existing data)

Set your key via env var:  GOOGLE_PLACES_KEY=...
Estimated cost: ~$0.034 per gym (Find Place + Details)
"""
import json
import logging
import math
import time
import difflib
from typing import Optional

import requests

from models import Gym

log = logging.getLogger(__name__)

_FIND_URL    = "https://maps.googleapis.com/maps/api/place/findplacefromtext/json"
_DETAILS_URL = "https://maps.googleapis.com/maps/api/place/details/json"

_COST_FIND    = 0.017   # USD per request
_COST_DETAILS = 0.017

_MIN_SIMILARITY = 0.55  # name match threshold (0–1)
_MAX_DIST_KM    = 0.5   # max distance from our coords


# ------------------------------------------------------------------
# Geo helpers
# ------------------------------------------------------------------

def _haversine_km(lat1: float, lon1: float, lat2: float, lon2: float) -> float:
    R = 6371.0
    dlat = math.radians(lat2 - lat1)
    dlon = math.radians(lon2 - lon1)
    a = (math.sin(dlat / 2) ** 2
         + math.cos(math.radians(lat1)) * math.cos(math.radians(lat2))
         * math.sin(dlon / 2) ** 2)
    return R * 2 * math.atan2(math.sqrt(a), math.sqrt(1 - a))


def _similarity(a: str, b: str) -> float:
    return difflib.SequenceMatcher(None, a.lower(), b.lower()).ratio()


# ------------------------------------------------------------------
# API calls
# ------------------------------------------------------------------

def _find_place_id(
    session: requests.Session, gym: Gym, api_key: str
) -> Optional[str]:
    """Return the Google place_id if a confident match is found."""
    resp = session.get(
        _FIND_URL,
        params={
            "input": f"{gym.name} {gym.city} jiu jitsu Spain",
            "inputtype": "textquery",
            "fields": "place_id,name,geometry",
            "locationbias": f"point:{gym.lat},{gym.lng}",
            "key": api_key,
        },
        timeout=10,
    )
    resp.raise_for_status()
    candidates = resp.json().get("candidates", [])
    if not candidates:
        return None

    best = candidates[0]
    loc  = best.get("geometry", {}).get("location", {})
    sim  = _similarity(gym.name, best.get("name", ""))
    dist = _haversine_km(gym.lat, gym.lng, loc.get("lat", 0), loc.get("lng", 0))

    if sim < _MIN_SIMILARITY or dist > _MAX_DIST_KM:
        log.debug(f"  No match for '{gym.name}' (sim={sim:.2f}, dist={dist:.2f}km)")
        return None

    log.debug(f"  Matched '{best['name']}' (sim={sim:.2f}, dist={dist:.2f}km)")
    return best.get("place_id")


def _fetch_details(
    session: requests.Session, place_id: str, api_key: str
) -> dict:
    resp = session.get(
        _DETAILS_URL,
        params={
            "place_id": place_id,
            "fields": (
                "name,formatted_phone_number,website,"
                "opening_hours,rating,user_ratings_total,formatted_address"
            ),
            "key": api_key,
        },
        timeout=10,
    )
    resp.raise_for_status()
    return resp.json().get("result", {})


def _parse_schedule(opening_hours: dict) -> Optional[str]:
    texts = (opening_hours or {}).get("weekday_text", [])
    return json.dumps(texts, ensure_ascii=False) if texts else None


# ------------------------------------------------------------------
# Public API
# ------------------------------------------------------------------

def enrich_gym(
    session: requests.Session,
    gym: Gym,
    api_key: str,
    sleep: float = 0.3,
) -> tuple[Gym, bool, float]:
    """
    Enrich one gym.  Returns (gym, was_enriched, cost_usd).
    Skips gyms that are already fully complete.
    """
    if gym.completeness_score >= 1.0:
        return gym, False, 0.0

    cost = 0.0
    try:
        place_id = _find_place_id(session, gym, api_key)
        cost += _COST_FIND
        time.sleep(sleep)

        if not place_id:
            return gym, False, cost

        details = _fetch_details(session, place_id, api_key)
        cost += _COST_DETAILS
        time.sleep(sleep)

        patch = Gym(
            name=gym.name, city=gym.city, country=gym.country,
            lat=gym.lat, lng=gym.lng,
            phone   = details.get("formatted_phone_number"),
            website = details.get("website"),
            address = details.get("formatted_address"),
            schedule= _parse_schedule(details.get("opening_hours")),
            rating  = details.get("rating"),
            rating_count = details.get("user_ratings_total"),
            source  = "google_places",
        )
        changed = gym.merge(patch)
        return gym, changed, cost

    except Exception as exc:
        log.warning(f"  Enrichment failed for '{gym.name}': {exc}")
        return gym, False, cost


def enrich_batch(
    gyms: list[Gym],
    api_key: str,
    sleep: float = 0.3,
    max_cost: float = 10.0,
) -> tuple[list[Gym], dict]:
    """
    Enrich a list of gyms until max_cost (USD) is reached.
    Returns (enriched_gyms, stats_dict).
    Estimated cost: ~$0.034 × number_of_gyms.
    """
    stats = {
        "total": len(gyms),
        "enriched": 0,
        "no_match": 0,
        "skipped_complete": 0,
        "errors": 0,
        "estimated_cost_usd": 0.0,
    }

    with requests.Session() as session:
        session.headers["User-Agent"] = "ScrapGym/1.0"

        for i, gym in enumerate(gyms, 1):
            if stats["estimated_cost_usd"] >= max_cost:
                log.warning(f"Cost ceiling ${max_cost:.2f} reached — stopping.")
                break

            log.info(
                f"[{i}/{len(gyms)}] {gym.name!r} ({gym.city})"
                f"  score={gym.completeness_score:.1f}"
            )

            gym, enriched, cost = enrich_gym(session, gym, api_key, sleep)
            stats["estimated_cost_usd"] += cost

            if enriched:
                stats["enriched"] += 1
                log.info(f"  ✓ enriched → score={gym.completeness_score:.1f}")
            elif gym.completeness_score >= 1.0:
                stats["skipped_complete"] += 1
            else:
                stats["no_match"] += 1

    return gyms, stats
