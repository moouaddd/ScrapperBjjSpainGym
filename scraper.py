"""
Atlas BJJ Spain — adaptive viewport scraper
Covers all of Spain via a tiled grid + recursive subdivision for dense zones.
"""
import argparse
import csv
import time
import logging
import unicodedata
from dataclasses import dataclass, field

import requests

API_URL = "https://atlas-bjj.com/api/gyms/viewport-lite"

# Geographic regions — each scraped independently and merged
REGIONS = {
    "mainland": {
        "north": 43.9, "south": 35.1,   # includes Ceuta/Melilla
        "east":  4.5,  "west": -9.5,
        "rows": 12,    "cols": 12,
    },
    "canarias": {
        "north": 29.5, "south": 27.3,   # all 7 islands
        "east": -13.3, "west": -18.2,
        "rows": 4,     "cols": 6,
    },
    "baleares": {                        # extra pass — mostly covered by mainland
        "north": 40.1, "south": 38.6,
        "east":  4.4,  "west":  1.1,
        "rows": 3,     "cols": 4,
    },
}

# Legacy constants kept for backwards-compat with collector/atlas_bjj.py
SPAIN_NORTH = REGIONS["mainland"]["north"]
SPAIN_SOUTH = REGIONS["mainland"]["south"]
SPAIN_EAST  = REGIONS["mainland"]["east"]
SPAIN_WEST  = REGIONS["mainland"]["west"]

DEFAULT_ROWS = 12
DEFAULT_COLS = 12
DEFAULT_OVERLAP = 0.12      # 12% overlap between adjacent cells
DEFAULT_THRESHOLD = 20      # subdivide if a cell returns >= this many gyms
DEFAULT_MAX_DEPTH = 3       # max recursive subdivision levels (4^3 = 64x base resolution)
DEFAULT_SLEEP = 1.0
MAX_RETRIES = 3
OUTPUT_FILE = "atlas_bjj.csv"

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# Deduplication helpers
# ---------------------------------------------------------------------------

def _ascii_lower(s: str) -> str:
    """Normalize unicode → ASCII → lowercase for cross-encoding dedup."""
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


def dedup_key(gym: dict) -> tuple:
    return (_ascii_lower(gym["name"]), round(gym["latitude"], 5), round(gym["longitude"], 5))


# ---------------------------------------------------------------------------
# Grid generation
# ---------------------------------------------------------------------------

def generate_grid(
    north: float,
    south: float,
    east: float,
    west: float,
    rows: int,
    cols: int,
    overlap: float = DEFAULT_OVERLAP,
) -> list[dict]:
    """
    Divide Spain into rows×cols cells with a fractional overlap on every edge.
    Overlap ensures gyms near cell borders are captured by both neighbors,
    and deduplication removes the redundancy later.
    """
    lat_step = (north - south) / rows
    lon_step = (east - west) / cols
    lat_pad = lat_step * overlap
    lon_pad = lon_step * overlap

    cells = []
    for r in range(rows):
        for c in range(cols):
            cells.append({
                "north": round(min(north, north - r * lat_step + lat_pad), 6),
                "south": round(max(south, north - (r + 1) * lat_step - lat_pad), 6),
                "east":  round(min(east,  west + (c + 1) * lon_step + lon_pad), 6),
                "west":  round(max(west,  west + c * lon_step - lon_pad), 6),
            })
    return cells


def subdivide(cell: dict) -> list[dict]:
    """Split one cell into 4 equal quadrants (NW, NE, SW, SE)."""
    mid_lat = (cell["north"] + cell["south"]) / 2
    mid_lon = (cell["east"] + cell["west"]) / 2
    return [
        {"north": cell["north"], "south": mid_lat, "east": mid_lon, "west": cell["west"]},
        {"north": cell["north"], "south": mid_lat, "east": cell["east"], "west": mid_lon},
        {"north": mid_lat,       "south": cell["south"], "east": mid_lon, "west": cell["west"]},
        {"north": mid_lat,       "south": cell["south"], "east": cell["east"], "west": mid_lon},
    ]


# ---------------------------------------------------------------------------
# API access
# ---------------------------------------------------------------------------

def fetch_cell(
    session: requests.Session,
    cell: dict,
    country: str = "ES",
    retries: int = MAX_RETRIES,
) -> list[dict]:
    params = {**cell, "country": country}
    for attempt in range(retries):
        try:
            resp = session.get(API_URL, params=params, timeout=15)
            resp.raise_for_status()
            data = resp.json()
            if isinstance(data, list):
                return data
            if isinstance(data, dict):
                return data.get("gyms", data.get("data", []))
            return []
        except Exception as exc:
            wait = 2 ** attempt
            log.warning(f"  Retry {attempt + 1}/{retries}: {exc} — waiting {wait}s")
            time.sleep(wait)
    log.error(f"  Giving up on cell {cell}")
    return []


def normalize(gym: dict) -> dict:
    lat = gym.get("lat") or gym.get("latitude") or 0.0
    lng = gym.get("lng") or gym.get("longitude") or 0.0
    return {
        "name":      (gym.get("name") or "").strip(),
        "city":      (gym.get("city") or "").strip(),
        "country":   (gym.get("country") or "ES").strip(),
        "latitude":  float(lat),
        "longitude": float(lng),
        "address":   (gym.get("address") or "").strip(),
        "website":   (gym.get("website") or gym.get("url") or "").strip(),
    }


# ---------------------------------------------------------------------------
# Scrape state — shared across recursive calls
# ---------------------------------------------------------------------------

@dataclass
class ScrapeState:
    seen: set = field(default_factory=set)
    gyms: list = field(default_factory=list)
    requests_made: int = 0
    subdivisions: int = 0
    sleep: float = DEFAULT_SLEEP
    verbose: bool = False

    def try_add(self, raw: list[dict]) -> int:
        """Normalize, dedup, and add gyms. Returns count of newly added gyms."""
        added = 0
        for g in raw:
            n = normalize(g)
            k = dedup_key(n)
            if k not in self.seen:
                self.seen.add(k)
                self.gyms.append(n)
                added += 1
        return added

    def status_line(self) -> str:
        return (
            f"Requests: {self.requests_made:>4} | "
            f"Subdivisions: {self.subdivisions:>3} | "
            f"Unique gyms: {len(self.gyms):>4}"
        )


# ---------------------------------------------------------------------------
# Adaptive fetch — recursive subdivision
# ---------------------------------------------------------------------------

def fetch_adaptive(
    session: requests.Session,
    cell: dict,
    state: ScrapeState,
    threshold: int,
    max_depth: int,
    depth: int = 0,
    label: str = "",
) -> None:
    raw = fetch_cell(session, cell)
    state.requests_made += 1

    indent = "  " * depth
    bbox = f"N={cell['north']:.3f} S={cell['south']:.3f} E={cell['east']:.3f} W={cell['west']:.3f}"

    # Always add results from this cell first — guarantees no gyms are lost
    added = state.try_add(raw)

    if state.verbose:
        star = " ★" if added > 0 else ""
        log.info(f"{indent}[{label}] {bbox} → {len(raw)} raw | +{added} new | total {len(state.gyms)}{star}")
    else:
        print(f"\r  {state.status_line()}   ", end="", flush=True)

    if len(raw) >= threshold and depth < max_depth:
        # Dense cell — also query sub-cells to catch any the API may have capped
        state.subdivisions += 1
        if state.verbose:
            log.info(f"{indent}  ↳ Dense ({len(raw)} ≥ {threshold}) → drilling into 4 sub-cells (depth {depth+1})")
        for i, sub in enumerate(subdivide(cell), 1):
            time.sleep(state.sleep)
            fetch_adaptive(session, sub, state, threshold, max_depth, depth + 1, f"{label}.{i}")


# ---------------------------------------------------------------------------
# Main scrape loop
# ---------------------------------------------------------------------------

def scrape_all(
    grid: list[dict],
    sleep: float = DEFAULT_SLEEP,
    verbose: bool = False,
    threshold: int = DEFAULT_THRESHOLD,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> tuple[list[dict], ScrapeState]:
    state = ScrapeState(sleep=sleep, verbose=verbose)
    total_base = len(grid)

    with requests.Session() as session:
        session.headers.update({"User-Agent": "Mozilla/5.0 (compatible; ScrapGym/1.0)"})
        for i, cell in enumerate(grid, 1):
            if verbose:
                log.info(f"\n=== Base cell [{i}/{total_base}] ===")
            else:
                print(
                    f"\r  Base cell [{i}/{total_base}] | {state.status_line()}   ",
                    end="", flush=True,
                )
            fetch_adaptive(session, cell, state, threshold, max_depth, depth=0, label=str(i))
            if i < total_base:
                time.sleep(sleep)

    if not verbose:
        print()
    return state.gyms, state


def scrape_regions(
    regions: dict | None = None,
    overlap: float = DEFAULT_OVERLAP,
    sleep: float = DEFAULT_SLEEP,
    verbose: bool = False,
    threshold: int = DEFAULT_THRESHOLD,
    max_depth: int = DEFAULT_MAX_DEPTH,
) -> tuple[list[dict], ScrapeState]:
    """
    Scrape all defined geographic regions and merge results.
    Uses per-region row/col settings from REGIONS dict.
    """
    if regions is None:
        regions = REGIONS

    combined_state = ScrapeState(sleep=sleep, verbose=verbose)

    for region_name, cfg in regions.items():
        log.info(f"\n{'─'*60}")
        log.info(f"  Region: {region_name.upper()}")
        log.info(f"{'─'*60}")

        grid = generate_grid(
            cfg["north"], cfg["south"], cfg["east"], cfg["west"],
            cfg["rows"], cfg["cols"], overlap,
        )
        log.info(f"  {cfg['rows']}×{cfg['cols']} = {len(grid)} base cells")

        _, state = scrape_all(grid, sleep=sleep, verbose=verbose,
                               threshold=threshold, max_depth=max_depth)

        # Merge region results into combined state (dedup across regions)
        added = 0
        for g_dict in state.gyms:
            key = (_ascii_lower(g_dict["name"]), round(g_dict["latitude"], 5), round(g_dict["longitude"], 5))
            if key not in combined_state.seen:
                combined_state.seen.add(key)
                combined_state.gyms.append(g_dict)
                added += 1

        combined_state.requests_made += state.requests_made
        combined_state.subdivisions  += state.subdivisions
        log.info(f"  +{added} new gyms from {region_name} (total: {len(combined_state.gyms)})")

    return combined_state.gyms, combined_state


# ---------------------------------------------------------------------------
# Output
# ---------------------------------------------------------------------------

def save_csv(gyms: list[dict], filename: str) -> None:
    fields = ["name", "city", "country", "latitude", "longitude", "address", "website"]
    with open(filename, "w", newline="", encoding="utf-8") as f:
        writer = csv.DictWriter(f, fieldnames=fields)
        writer.writeheader()
        writer.writerows(gyms)
    log.info(f"Saved {len(gyms)} gyms → '{filename}'")


# ---------------------------------------------------------------------------
# CLI entry point
# ---------------------------------------------------------------------------

def main() -> None:
    parser = argparse.ArgumentParser(
        description="Atlas BJJ Spain scraper — adaptive viewport grid",
        formatter_class=argparse.ArgumentDefaultsHelpFormatter,
    )
    parser.add_argument("--rows",      type=int,   default=DEFAULT_ROWS,      help="Base grid rows")
    parser.add_argument("--cols",      type=int,   default=DEFAULT_COLS,      help="Base grid columns")
    parser.add_argument("--overlap",   type=float, default=DEFAULT_OVERLAP,   help="Cell overlap fraction (0.0–0.3)")
    parser.add_argument("--threshold", type=int,   default=DEFAULT_THRESHOLD, help="Subdivide cell if it returns >= N gyms")
    parser.add_argument("--max-depth", type=int,   default=DEFAULT_MAX_DEPTH, help="Max subdivision depth")
    parser.add_argument("--sleep",     type=float, default=DEFAULT_SLEEP,     help="Seconds between requests")
    parser.add_argument("--output",    default=OUTPUT_FILE,                   help="Output CSV filename")
    parser.add_argument("--verbose",   action="store_true",                   help="Per-cell logging")
    args = parser.parse_args()

    total_base = sum(r["rows"] * r["cols"] for r in REGIONS.values())
    log.info("=" * 60)
    log.info("  Atlas BJJ Spain — Adaptive Grid Scraper")
    log.info("=" * 60)
    log.info(f"  Regions      : {', '.join(REGIONS)}")
    log.info(f"  Base cells   : {total_base} total across all regions")
    log.info(f"  Overlap      : {args.overlap:.0%}")
    log.info(f"  Subdivision  : threshold={args.threshold} | max depth={args.max_depth}")
    log.info(f"  Rate limit   : {args.sleep}s between requests")
    log.info(f"  Output       : {args.output}")
    log.info("=" * 60 + "\n")

    gyms, state = scrape_regions(
        overlap=args.overlap,
        sleep=args.sleep,
        verbose=args.verbose,
        threshold=args.threshold,
        max_depth=args.max_depth,
    )

    log.info("\n" + "=" * 60)
    log.info(f"  Total requests   : {state.requests_made}")
    log.info(f"  Subdivisions     : {state.subdivisions} dense cells split")
    log.info(f"  Unique gyms      : {len(gyms)}")
    log.info("=" * 60)
    save_csv(gyms, args.output)


if __name__ == "__main__":
    main()
