"""
Data normalization and in-memory deduplication.
Call clean_gym() on every Gym before storing,
and dedup() to collapse duplicates from overlapping scrape passes.
"""
import re
import unicodedata
from models import Gym


# ------------------------------------------------------------------
# Field normalizers
# ------------------------------------------------------------------

def normalize_name(name: str) -> str:
    name = unicodedata.normalize("NFKC", name).strip()
    return re.sub(r"\s+", " ", name)


def normalize_city(city: str) -> str:
    city = unicodedata.normalize("NFKC", city).strip()
    return city.title()


def normalize_phone(raw: str) -> str | None:
    """Standardize to +34XXXXXXXXX format when possible."""
    if not raw:
        return None
    digits = re.sub(r"[^\d+]", "", raw)
    if len(digits) < 9:
        return None
    if not digits.startswith("+"):
        if digits.startswith("0034"):
            digits = "+" + digits[2:]
        elif digits.startswith("34") and len(digits) == 11:
            digits = "+" + digits
        elif len(digits) == 9:
            digits = "+34" + digits
    return digits


def normalize_website(url: str) -> str | None:
    if not url:
        return None
    url = url.strip()
    if not re.match(r"^https?://", url):
        url = "https://" + url
    return url


# ------------------------------------------------------------------
# Full gym clean
# ------------------------------------------------------------------

def clean_gym(gym: Gym) -> Gym:
    gym.name    = normalize_name(gym.name)
    gym.city    = normalize_city(gym.city)
    gym.phone   = normalize_phone(gym.phone or "")
    gym.website = normalize_website(gym.website or "")
    # Recompute score after normalization (phone/website may have been wiped)
    gym.completeness_score = gym._compute_completeness()
    return gym


# ------------------------------------------------------------------
# In-memory deduplication
# ------------------------------------------------------------------

def dedup(gyms: list[Gym]) -> list[Gym]:
    """
    Collapse duplicates by identity key (normalized name + rounded coords).
    When two records match, merge them so no field is lost.
    """
    seen: dict[tuple, Gym] = {}
    for g in gyms:
        k = g.dedup_key
        if k not in seen:
            seen[k] = g
        else:
            seen[k].merge(g)
    return list(seen.values())
