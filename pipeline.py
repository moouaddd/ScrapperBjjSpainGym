"""
ScrapGym Pipeline — BJJ Academy Directory Builder

Commands:
  import-csv   Import existing atlas_bjj.csv into the database
  collect      Scrape Atlas BJJ live → database
  enrich       Enrich incomplete gyms via Google Places API
  export       Export database → CSV
  stats        Show completeness statistics
"""
import argparse
import csv
import logging
import os
import sys

logging.basicConfig(level=logging.INFO, format="%(message)s")
log = logging.getLogger(__name__)

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

from models import Gym
from storage.database import Database
from normalizer.cleaner import clean_gym, dedup


# ─────────────────────────────────────────────────────────────────────────────
# Commands
# ─────────────────────────────────────────────────────────────────────────────

def cmd_import_csv(args):
    """Import an existing CSV file (e.g. atlas_bjj.csv) into the database."""
    path = args.file
    if not os.path.exists(path):
        log.error(f"File not found: {path}")
        sys.exit(1)

    log.info(f"Importing '{path}' …")
    gyms: list[Gym] = []
    skipped = 0

    with open(path, encoding="utf-8") as f:
        for row in csv.DictReader(f):
            try:
                lat = float(row.get("latitude") or row.get("lat") or 0)
                lng = float(row.get("longitude") or row.get("lng") or 0)
                name = (row.get("name") or "").strip()
                if not name or not lat or not lng:
                    skipped += 1
                    continue
                g = Gym(
                    name    = name,
                    city    = (row.get("city") or "").strip(),
                    country = (row.get("country") or "ES").strip() or "ES",
                    lat     = lat,
                    lng     = lng,
                    phone   = row.get("phone") or None,
                    email   = row.get("email") or None,
                    website = row.get("website") or None,
                    address = row.get("address") or None,
                    rating  = float(row["rating"]) if row.get("rating") else None,
                    source  = row.get("source") or "atlas_bjj",
                )
                gyms.append(clean_gym(g))
            except (ValueError, KeyError):
                skipped += 1

    gyms = dedup(gyms)
    log.info(f"Parsed {len(gyms)} unique gyms ({skipped} rows skipped)")

    with Database(args.db) as db:
        db.upsert_many(gyms)
        log.info(f"Database now has {db.count()} gyms total")
        _print_stats(db)


def cmd_collect(args):
    """Run the Atlas BJJ adaptive scraper and save results to the database."""
    from collector.atlas_bjj import collect

    log.info("Starting Atlas BJJ collection (mainland + Canarias + Baleares) …")
    gyms, scrape_stats = collect(verbose=args.verbose)
    gyms = [clean_gym(g) for g in gyms]
    gyms = dedup(gyms)

    log.info(
        f"Scraper: {scrape_stats['requests_made']} requests | "
        f"{scrape_stats['subdivisions']} subdivisions | "
        f"{len(gyms)} unique gyms"
    )

    with Database(args.db) as db:
        db.upsert_many(gyms)
        log.info(f"Database now has {db.count()} gyms total")
        _print_stats(db)


def cmd_enrich(args):
    """Enrich incomplete gyms using the Google Places API."""
    from enrichment.google_places import enrich_batch

    api_key = args.api_key or os.environ.get("GOOGLE_PLACES_KEY", "")
    if not api_key:
        log.error(
            "Google Places API key required.\n"
            "  Pass --api-key YOUR_KEY  or  set env var GOOGLE_PLACES_KEY=..."
        )
        sys.exit(1)

    with Database(args.db) as db:
        gyms = db.get_incomplete(max_score=args.max_score)
        if not gyms:
            log.info("All gyms are already fully enriched.")
            _print_stats(db)
            return

        log.info(
            f"Enriching {len(gyms)} gyms (score ≤ {args.max_score:.1f}) "
            f"| budget ${args.max_cost:.2f}"
        )
        enriched_gyms, stats = enrich_batch(
            gyms, api_key,
            sleep=args.sleep,
            max_cost=args.max_cost,
        )

        db.upsert_many(enriched_gyms)

        log.info("\n" + "─" * 50)
        log.info(f"  Enriched:       {stats['enriched']}")
        log.info(f"  No match:       {stats['no_match']}")
        log.info(f"  Estimated cost: ${stats['estimated_cost_usd']:.2f}")
        log.info("─" * 50)
        _print_stats(db)


def cmd_export(args):
    """Export the database to a clean CSV file."""
    with Database(args.db) as db:
        count = db.export_csv(args.output)
        log.info(f"Exported {count} gyms → '{args.output}'")


def cmd_stats(args):
    """Print completeness statistics for the current database."""
    with Database(args.db) as db:
        if db.count() == 0:
            log.info("Database is empty. Run 'import-csv' or 'collect' first.")
            return
        _print_stats(db, detailed=True)


# ─────────────────────────────────────────────────────────────────────────────
# Helpers
# ─────────────────────────────────────────────────────────────────────────────

def _print_stats(db: Database, detailed: bool = False) -> None:
    s = db.stats()
    total = s["total"] or 1
    pct = lambda n: f"{n}/{total} ({n / total * 100:.1f}%)"

    log.info("")
    log.info("═" * 52)
    log.info(f"  Total gyms         : {s['total']}")
    log.info(f"  Avg completeness   : {s['avg_score']:.2f} / 1.00")
    log.info(f"  Fully complete     : {pct(s['complete'])}")
    if detailed:
        log.info("  ─────────────────────────────────────────────")
        log.info(f"  Has phone          : {pct(s['has_phone'])}")
        log.info(f"  Has email          : {pct(s['has_email'])}")
        log.info(f"  Has website        : {pct(s['has_website'])}")
        log.info(f"  Has schedule       : {pct(s['has_schedule'])}")
        log.info(f"  Has rating         : {pct(s['has_rating'])}")
    log.info("═" * 52)


# ─────────────────────────────────────────────────────────────────────────────
# CLI
# ─────────────────────────────────────────────────────────────────────────────

def main() -> None:
    parser = argparse.ArgumentParser(
        prog="pipeline",
        description="ScrapGym — BJJ Academy Data Pipeline",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog=__doc__,
    )
    parser.add_argument(
        "--db", default="gyms.db",
        help="SQLite database file (default: gyms.db)",
    )
    sub = parser.add_subparsers(dest="command", required=True)

    # import-csv
    p = sub.add_parser("import-csv", help="Import CSV → database")
    p.add_argument("--file", default="atlas_bjj.csv", help="CSV file to import")

    # collect
    p = sub.add_parser("collect", help="Scrape Atlas BJJ live → database")
    p.add_argument("--verbose", action="store_true")

    # enrich
    p = sub.add_parser("enrich", help="Enrich gyms via Google Places API")
    p.add_argument("--api-key",   default="", help="Google Places API key")
    p.add_argument("--max-cost",  type=float, default=10.0,
                   help="Max USD to spend (default $10 ≈ 290 gyms)")
    p.add_argument("--max-score", type=float, default=0.8,
                   help="Only enrich gyms with score ≤ this (default 0.8)")
    p.add_argument("--sleep",     type=float, default=0.3,
                   help="Seconds between API calls (default 0.3)")

    # export
    p = sub.add_parser("export", help="Export database → CSV")
    p.add_argument("--output", default="gyms_export.csv")

    # stats
    sub.add_parser("stats", help="Show completeness statistics")

    args = parser.parse_args()
    {
        "import-csv": cmd_import_csv,
        "collect":    cmd_collect,
        "enrich":     cmd_enrich,
        "export":     cmd_export,
        "stats":      cmd_stats,
    }[args.command](args)


if __name__ == "__main__":
    main()
