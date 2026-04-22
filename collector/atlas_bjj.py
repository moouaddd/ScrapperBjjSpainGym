"""
Atlas BJJ collector — wraps the viewport scraper and returns list[Gym].
This is the entry point for the data collection phase.
"""
import sys
import os

# Allow importing from project root regardless of working directory
sys.path.insert(0, os.path.dirname(os.path.dirname(os.path.abspath(__file__))))

from scraper import (
    scrape_regions,
    DEFAULT_OVERLAP,
    DEFAULT_THRESHOLD,
    DEFAULT_MAX_DEPTH,
    DEFAULT_SLEEP,
)
from models import Gym


def collect(
    overlap: float = DEFAULT_OVERLAP,
    threshold: int = DEFAULT_THRESHOLD,
    max_depth: int = DEFAULT_MAX_DEPTH,
    sleep: float = DEFAULT_SLEEP,
    verbose: bool = False,
) -> tuple[list[Gym], dict]:
    """
    Scrape all Spanish regions (mainland + Canarias + Baleares)
    and return (gyms, scrape_stats).
    """
    raw_list, state = scrape_regions(
        overlap=overlap, sleep=sleep, verbose=verbose,
        threshold=threshold, max_depth=max_depth,
    )

    gyms = [
        Gym(
            name    = g["name"],
            city    = g["city"],
            country = g.get("country") or "ES",
            lat     = g["latitude"],
            lng     = g["longitude"],
            website = g.get("website") or None,
            address = g.get("address") or None,
            source  = "atlas_bjj",
        )
        for g in raw_list
        if g.get("name") and g.get("latitude") and g.get("longitude")
    ]

    scrape_stats = {
        "requests_made": state.requests_made,
        "subdivisions":  state.subdivisions,
        "raw_count":     len(raw_list),
        "gym_count":     len(gyms),
    }
    return gyms, scrape_stats
