"""Core data types that flow through the pipeline.

Telemetry + Frame come in from the drone, Detection comes out of perception,
Track is the agent's memory of one real-world object across frames, and
Alert is what we push to the security operator.
"""
from __future__ import annotations

from dataclasses import dataclass, field, asdict
from datetime import datetime
from typing import Optional


@dataclass
class Telemetry:
    ts: datetime
    zone: str                 # named area the drone camera is looking at
    x: float                  # local map coordinates in metres (dock = 0,0)
    y: float
    altitude_m: float
    battery_pct: float
    wind_mps: float = 0.0
    heading_deg: float = 0.0


@dataclass
class Frame:
    frame_id: int
    ts: datetime
    description: str          # simulated "vision output" for this frame
    telemetry: Telemetry


@dataclass
class Detection:
    category: str             # person | vehicle | hazard | object | infrastructure
    label: str                # human readable: "blue Ford F150 pickup"
    vtype: Optional[str] = None   # normalised type: pickup, van, sedan, person, smoke...
    color: Optional[str] = None
    make: Optional[str] = None
    model: Optional[str] = None
    action: Optional[str] = None  # entering, exiting, loitering, climbing, parked...
    count: int = 1
    attributes: list[str] = field(default_factory=list)  # e.g. "red jacket", "hoodie"
    zone: str = "unknown"
    confidence: float = 0.9
    track_id: Optional[str] = None

    def signature(self) -> str:
        """Identity key used to re-identify the same object across frames."""
        if self.category == "vehicle":
            parts = [self.color, self.make, self.model, self.vtype]
        else:
            parts = [self.vtype, *sorted(self.attributes)]
        return "|".join(p.lower() for p in parts if p)

    def to_dict(self) -> dict:
        return asdict(self)


@dataclass
class Track:
    """The agent's memory of one object over the whole day."""
    track_id: str
    category: str
    label: str
    signature: str
    first_seen: datetime
    last_seen: datetime
    zones: list[str] = field(default_factory=list)
    frame_ids: list[int] = field(default_factory=list)
    visits: int = 1                       # distinct arrivals on the property
    visit_start: Optional[datetime] = None
    zone_since: Optional[datetime] = None  # when it arrived in its current zone
    current_zone: Optional[str] = None
    last_action: Optional[str] = None

    def dwell_seconds(self, now: datetime) -> float:
        start = self.zone_since or self.first_seen
        return (now - start).total_seconds()


@dataclass
class Alert:
    alert_id: str
    ts: datetime
    rule: str
    kind: str          # security | safety
    severity: str      # info | low | medium | high | critical
    message: str
    recommendation: str
    zone: str
    frame_id: int
    track_id: Optional[str] = None

    def to_dict(self) -> dict:
        d = asdict(self)
        d["ts"] = self.ts.isoformat()
        return d


SEVERITY_ORDER = {"info": 0, "low": 1, "medium": 2, "high": 3, "critical": 4}
