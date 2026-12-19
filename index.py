"""Frame-by-frame index in SQLite.

Three tables:
  frames      one row per frame (time, telemetry, raw description, agent caption)
  detections  one row per object seen in a frame (linked to a track id)
  alerts      alerts the rule engine raised
plus an FTS5 full-text table over descriptions and captions for free-text search.

Why SQLite: zero setup, ships with Python, indexes on ts/category/zone give
fast "by time" and "by object" queries, and FTS5 handles keyword search.
At fleet scale the same schema maps onto Postgres/TimescaleDB, with a vector
store (pgvector / Qdrant) for CLIP-embedding similarity search.
"""
from __future__ import annotations

import sqlite3
from datetime import datetime
from typing import Optional

from .models import Alert, Detection, Frame

SCHEMA = """
CREATE TABLE IF NOT EXISTS frames (
    frame_id INTEGER PRIMARY KEY, ts TEXT NOT NULL, zone TEXT, x REAL, y REAL,
    altitude_m REAL, battery_pct REAL, wind_mps REAL,
    description TEXT, caption TEXT, n_detections INTEGER DEFAULT 0
);
CREATE INDEX IF NOT EXISTS ix_frames_ts ON frames(ts);
CREATE INDEX IF NOT EXISTS ix_frames_zone ON frames(zone);

CREATE TABLE IF NOT EXISTS detections (
    id INTEGER PRIMARY KEY AUTOINCREMENT, frame_id INTEGER, ts TEXT,
    category TEXT, label TEXT, vtype TEXT, color TEXT, make TEXT, model TEXT,
    action TEXT, count INTEGER, zone TEXT, track_id TEXT, tags TEXT,
    FOREIGN KEY(frame_id) REFERENCES frames(frame_id)
);
CREATE INDEX IF NOT EXISTS ix_det_ts ON detections(ts);
CREATE INDEX IF NOT EXISTS ix_det_cat ON detections(category, vtype);
CREATE INDEX IF NOT EXISTS ix_det_track ON detections(track_id);

CREATE TABLE IF NOT EXISTS alerts (
    alert_id TEXT PRIMARY KEY, ts TEXT, rule TEXT, kind TEXT, severity TEXT,
    message TEXT, recommendation TEXT, zone TEXT, frame_id INTEGER, track_id TEXT
);

CREATE VIRTUAL TABLE IF NOT EXISTS frames_fts USING fts5(
    description, caption, content='frames', content_rowid='frame_id'
);
"""

# Words a user might type -> what we stored. "truck" should find pickups too.
SYNONYMS = {
    "truck": ["truck", "pickup"], "trucks": ["truck", "pickup"],
    "pickup": ["pickup"], "car": ["car", "sedan", "suv"], "cars": ["car", "sedan", "suv"],
    "vehicle": None, "vehicles": None, "van": ["van"], "vans": ["van"],
    "person": None, "people": None, "persons": None,
    "fire": ["fire", "smoke"], "smoke": ["smoke", "fire"], "bike": ["motorcycle", "bicycle"],
}
CATEGORY_WORDS = {"vehicle": "vehicle", "vehicles": "vehicle", "person": "person",
                  "people": "person", "persons": "person", "hazard": "hazard",
                  "hazards": "hazard"}


def _tags(d: Detection) -> str:
    tags = {d.category, d.vtype or "", d.color or "", (d.make or "").lower(),
            (d.model or "").lower().replace(" ", ""), d.action or "", d.zone}
    if d.vtype in ("pickup", "truck"):
        tags.update({"truck", "pickup"})
    if d.vtype in ("sedan", "suv", "car"):
        tags.add("car")
    tags.update(a.lower() for a in d.attributes)
    return " ".join(sorted(t for t in tags if t))


class FrameIndex:
    def __init__(self, path: str = ":memory:"):
        self.conn = sqlite3.connect(path, check_same_thread=False)
        self.conn.row_factory = sqlite3.Row
        self.conn.executescript(SCHEMA)

    # ------------------------------------------------------------- writes
    def add_frame(self, frame: Frame, caption: str, detections: list[Detection]) -> None:
        t = frame.telemetry
        c = self.conn
        c.execute("INSERT OR REPLACE INTO frames VALUES (?,?,?,?,?,?,?,?,?,?,?)",
                  (frame.frame_id, frame.ts.isoformat(), t.zone, t.x, t.y, t.altitude_m,
                   t.battery_pct, t.wind_mps, frame.description, caption, len(detections)))
        c.execute("INSERT INTO frames_fts(rowid, description, caption) VALUES (?,?,?)",
                  (frame.frame_id, frame.description, caption))
        for d in detections:
            c.execute("""INSERT INTO detections(frame_id, ts, category, label, vtype, color,
                      make, model, action, count, zone, track_id, tags)
                      VALUES (?,?,?,?,?,?,?,?,?,?,?,?,?)""",
                      (frame.frame_id, frame.ts.isoformat(), d.category, d.label, d.vtype,
                       d.color, d.make, d.model, d.action, d.count, d.zone, d.track_id,
                       _tags(d)))
        c.commit()

    def add_alert(self, a: Alert) -> None:
        self.conn.execute("INSERT OR REPLACE INTO alerts VALUES (?,?,?,?,?,?,?,?,?,?)",
                          (a.alert_id, a.ts.isoformat(), a.rule, a.kind, a.severity,
                           a.message, a.recommendation, a.zone, a.frame_id, a.track_id))
        self.conn.commit()

    # ------------------------------------------------------------ queries
    def query_detections(self, obj: Optional[str] = None, color: Optional[str] = None,
                         zone: Optional[str] = None, start: Optional[datetime] = None,
                         end: Optional[datetime] = None, track_id: Optional[str] = None,
                         limit: int = 500) -> list[dict]:
        """Query by object and/or time. obj accepts natural words: 'truck',
        'people', 'F150', 'blue truck', 'smoke'."""
        sql, args = ["SELECT * FROM detections WHERE 1=1"], []
        if obj:
            for word in obj.lower().replace("-", "").split():
                if word in ("all", "events", "event", "show", "the", "a", "s"):
                    continue
                if word in CATEGORY_WORDS:
                    sql.append("AND category = ?")
                    args.append(CATEGORY_WORDS[word])
                    continue
                options = SYNONYMS.get(word) or [word.rstrip("s") if word.endswith("s")
                                                  and len(word) > 3 else word]
                sql.append("AND (" + " OR ".join("(' ' || tags || ' ') LIKE ?"
                                                 for _ in options) + ")")
                args.extend(f"% {o}%" for o in options)
        if color:
            sql.append("AND color = ?")
            args.append(color.lower())
        if zone:
            sql.append("AND zone = ?")
            args.append(zone)
        if start:
            sql.append("AND ts >= ?")
            args.append(start.isoformat())
        if end:
            sql.append("AND ts <= ?")
            args.append(end.isoformat())
        if track_id:
            sql.append("AND track_id = ?")
            args.append(track_id)
        sql.append("ORDER BY ts LIMIT ?")
        args.append(limit)
        return [dict(r) for r in self.conn.execute(" ".join(sql), args)]

    def query_frames(self, start: Optional[datetime] = None, end: Optional[datetime] = None,
                     zone: Optional[str] = None, text: Optional[str] = None,
                     only_with_detections: bool = False, limit: int = 500) -> list[dict]:
        if text:
            q = " OR ".join(f'"{w}"' for w in text.replace('"', "").split() if w)
            sql = ["SELECT f.* FROM frames f JOIN frames_fts s ON s.rowid = f.frame_id "
                   "WHERE frames_fts MATCH ?"]
            args: list = [q]
        else:
            sql, args = ["SELECT f.* FROM frames f WHERE 1=1"], []
        if start:
            sql.append("AND f.ts >= ?")
            args.append(start.isoformat())
        if end:
            sql.append("AND f.ts <= ?")
            args.append(end.isoformat())
        if zone:
            sql.append("AND f.zone = ?")
            args.append(zone)
        if only_with_detections:
            sql.append("AND f.n_detections > 0")
        sql.append("ORDER BY f.ts LIMIT ?")
        args.append(limit)
        return [dict(r) for r in self.conn.execute(" ".join(sql), args)]

    def alerts(self, kind: Optional[str] = None, min_severity: Optional[str] = None) -> list[dict]:
        from .models import SEVERITY_ORDER
        rows = [dict(r) for r in self.conn.execute("SELECT * FROM alerts ORDER BY ts")]
        if kind:
            rows = [r for r in rows if r["kind"] == kind]
        if min_severity:
            floor = SEVERITY_ORDER[min_severity]
            rows = [r for r in rows if SEVERITY_ORDER[r["severity"]] >= floor]
        return rows

    def object_counts(self) -> list[dict]:
        sql = """SELECT category, vtype, COUNT(*) AS sightings,
                 COUNT(DISTINCT track_id) AS unique_objects
                 FROM detections GROUP BY category, vtype ORDER BY sightings DESC"""
        return [dict(r) for r in self.conn.execute(sql)]

    def frame_count(self) -> int:
        return self.conn.execute("SELECT COUNT(*) FROM frames").fetchone()[0]
