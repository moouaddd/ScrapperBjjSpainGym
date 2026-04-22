"""
SQLite storage layer.
Handles upsert (merge on conflict), completeness tracking, and CSV export.
"""
import csv
import logging
import sqlite3
from datetime import datetime, timezone

from models import Gym

log = logging.getLogger(__name__)

_SCHEMA = """
CREATE TABLE IF NOT EXISTS gyms (
    id                  INTEGER PRIMARY KEY AUTOINCREMENT,
    name                TEXT    NOT NULL,
    city                TEXT    NOT NULL,
    country             TEXT    NOT NULL DEFAULT 'ES',
    lat                 REAL    NOT NULL,
    lng                 REAL    NOT NULL,
    phone               TEXT,
    email               TEXT,
    website             TEXT,
    address             TEXT,
    schedule            TEXT,
    rating              REAL,
    rating_count        INTEGER,
    source              TEXT    NOT NULL DEFAULT 'unknown',
    completeness_score  REAL    NOT NULL DEFAULT 0.0,
    created_at          TEXT    NOT NULL DEFAULT (datetime('now')),
    updated_at          TEXT    NOT NULL DEFAULT (datetime('now'))
);

-- Dedup index: (normalized name, lat×10⁻⁵, lng×10⁻⁵)
CREATE UNIQUE INDEX IF NOT EXISTS idx_gyms_identity
    ON gyms (LOWER(name), ROUND(lat, 5), ROUND(lng, 5));

CREATE INDEX IF NOT EXISTS idx_gyms_score
    ON gyms (completeness_score);

CREATE INDEX IF NOT EXISTS idx_gyms_city
    ON gyms (city);
"""

_CSV_FIELDS = [
    "name", "city", "country", "lat", "lng",
    "phone", "email", "website", "address",
    "rating", "rating_count", "completeness_score", "source",
]


class Database:
    def __init__(self, path: str = "gyms.db"):
        self.path = path
        self._con = sqlite3.connect(path)
        self._con.row_factory = sqlite3.Row
        self._con.executescript(_SCHEMA)
        self._con.commit()

    def close(self) -> None:
        self._con.close()

    def __enter__(self) -> "Database":
        return self

    def __exit__(self, *_) -> None:
        self.close()

    # ------------------------------------------------------------------
    # Write
    # ------------------------------------------------------------------

    def upsert(self, gym: Gym) -> None:
        """
        Insert gym if it doesn't exist, otherwise fill any NULL fields
        that now have a value (never overwrites existing non-null data).
        """
        now = datetime.now(timezone.utc).isoformat()
        self._con.execute(
            """
            INSERT INTO gyms
                (name, city, country, lat, lng, phone, email, website, address,
                 schedule, rating, rating_count, source, completeness_score,
                 created_at, updated_at)
            VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?,?,?,?)
            ON CONFLICT(LOWER(name), ROUND(lat,5), ROUND(lng,5)) DO UPDATE SET
                phone              = COALESCE(phone,          excluded.phone),
                email              = COALESCE(email,          excluded.email),
                website            = COALESCE(website,        excluded.website),
                address            = COALESCE(address,        excluded.address),
                schedule           = COALESCE(schedule,       excluded.schedule),
                rating             = COALESCE(rating,         excluded.rating),
                rating_count       = COALESCE(rating_count,   excluded.rating_count),
                completeness_score = MAX(completeness_score,  excluded.completeness_score),
                updated_at         = excluded.updated_at
            """,
            (
                gym.name, gym.city, gym.country, gym.lat, gym.lng,
                gym.phone, gym.email, gym.website, gym.address,
                gym.schedule, gym.rating, gym.rating_count,
                gym.source, gym.completeness_score, now, now,
            ),
        )
        self._con.commit()

    def upsert_many(self, gyms: list) -> None:
        for g in gyms:
            self.upsert(g)

    # ------------------------------------------------------------------
    # Read
    # ------------------------------------------------------------------

    def count(self) -> int:
        return self._con.execute("SELECT COUNT(*) FROM gyms").fetchone()[0]

    def get_all(self) -> list:
        rows = self._con.execute(
            "SELECT * FROM gyms ORDER BY city, name"
        ).fetchall()
        return [self._row_to_gym(r) for r in rows]

    def get_incomplete(self, max_score: float = 0.8) -> list:
        """Return gyms with completeness_score <= max_score, lowest first."""
        rows = self._con.execute(
            "SELECT * FROM gyms WHERE completeness_score <= ? ORDER BY completeness_score ASC",
            (max_score,),
        ).fetchall()
        return [self._row_to_gym(r) for r in rows]

    def stats(self) -> dict:
        row = self._con.execute(
            """
            SELECT
                COUNT(*)                                                   AS total,
                SUM(CASE WHEN completeness_score = 1.0 THEN 1 ELSE 0 END) AS complete,
                ROUND(AVG(completeness_score), 3)                          AS avg_score,
                SUM(CASE WHEN phone    IS NOT NULL THEN 1 ELSE 0 END)      AS has_phone,
                SUM(CASE WHEN email    IS NOT NULL THEN 1 ELSE 0 END)      AS has_email,
                SUM(CASE WHEN website  IS NOT NULL THEN 1 ELSE 0 END)      AS has_website,
                SUM(CASE WHEN schedule IS NOT NULL THEN 1 ELSE 0 END)      AS has_schedule,
                SUM(CASE WHEN rating   IS NOT NULL THEN 1 ELSE 0 END)      AS has_rating
            FROM gyms
            """
        ).fetchone()
        return dict(row)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def export_csv(self, path: str = "gyms_export.csv") -> int:
        gyms = self.get_all()
        with open(path, "w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=_CSV_FIELDS)
            writer.writeheader()
            for g in gyms:
                writer.writerow({
                    k: ("" if (v := getattr(g, k, None)) is None else v)
                    for k in _CSV_FIELDS
                })
        return len(gyms)

    # ------------------------------------------------------------------
    # Internal
    # ------------------------------------------------------------------

    def _row_to_gym(self, row: sqlite3.Row) -> Gym:
        return Gym(
            name=row["name"],
            city=row["city"],
            country=row["country"],
            lat=row["lat"],
            lng=row["lng"],
            phone=row["phone"],
            email=row["email"],
            website=row["website"],
            address=row["address"],
            schedule=row["schedule"],
            rating=row["rating"],
            rating_count=row["rating_count"],
            source=row["source"],
        )
