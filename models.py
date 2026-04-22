"""
Core data model for a BJJ academy.
Only name, city, country, lat, lng are required.
All other fields are optional and progressively enrichable.
"""
import unicodedata
from dataclasses import dataclass, field
from typing import Optional


def _norm(s: str) -> str:
    return unicodedata.normalize("NFKD", s).encode("ascii", "ignore").decode().lower().strip()


@dataclass
class Gym:
    # --- Required identity fields ---
    name: str
    city: str
    country: str
    lat: float
    lng: float

    # --- Enrichable optional fields ---
    phone: Optional[str] = None
    email: Optional[str] = None
    website: Optional[str] = None
    address: Optional[str] = None
    schedule: Optional[str] = None      # JSON-encoded list of weekday strings
    rating: Optional[float] = None
    rating_count: Optional[int] = None

    # --- Metadata ---
    source: str = "unknown"
    completeness_score: float = field(default=0.0, init=False, compare=False)

    def __post_init__(self):
        # Collapse empty strings to None so score is accurate
        for f in ("phone", "email", "website", "address", "schedule"):
            if getattr(self, f) == "":
                setattr(self, f, None)
        self.completeness_score = self._compute_completeness()

    def _compute_completeness(self) -> float:
        """0.0–1.0 quality score based on filled optional fields."""
        score = 0.0
        if self.phone:    score += 0.2
        if self.email:    score += 0.2
        if self.website:  score += 0.2
        if self.schedule: score += 0.2
        if self.rating:   score += 0.2
        return round(score, 2)

    def merge(self, other: "Gym") -> bool:
        """
        Fill any missing field from other (never overwrites existing data).
        Recomputes completeness_score after merge.
        Returns True if anything changed.
        """
        changed = False
        for f in ("phone", "email", "website", "address", "schedule", "rating", "rating_count"):
            if getattr(self, f) is None and getattr(other, f) is not None:
                setattr(self, f, getattr(other, f))
                changed = True
        if changed:
            self.completeness_score = self._compute_completeness()
        return changed

    @property
    def dedup_key(self) -> tuple:
        """Canonical identity key: normalized name + rounded coordinates."""
        return (_norm(self.name), round(self.lat, 5), round(self.lng, 5))

    def __repr__(self) -> str:
        return (
            f"Gym({self.name!r}, {self.city}, score={self.completeness_score:.1f}, "
            f"src={self.source})"
        )
