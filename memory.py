"""Agent memory: re-identifies objects across frames and keeps day-level context.

This is what lets the agent say "blue Ford F150 entered twice today" instead
of treating every frame on its own. Each detection is linked to a Track.
"""
from __future__ import annotations

from datetime import datetime, timedelta
from typing import Optional

from .models import Detection, Track

ANON_MATCH_WINDOW = timedelta(minutes=10)   # same unnamed person if seen again this soon
LOST_SIGHT = timedelta(minutes=10)          # gap after which dwell timer restarts
NEW_VISIT_GAP = timedelta(minutes=45)


class Memory:
    def __init__(self, entry_zones: set[str]):
        self.tracks: dict[str, Track] = {}
        self.entry_zones = entry_zones
        self._counter: dict[str, int] = {}

    # ------------------------------------------------------------------ ids
    def _new_id(self, category: str) -> str:
        prefix = {"person": "P", "vehicle": "V", "hazard": "H"}.get(category, "O")
        self._counter[prefix] = self._counter.get(prefix, 0) + 1
        return f"{prefix}{self._counter[prefix]:03d}"

    # ------------------------------------------------------------ matching
    def _match(self, det: Detection, ts: datetime) -> Optional[Track]:
        sig = det.signature()
        generic = sig in ("person", "car", "vehicle", "truck", "van") or not sig
        candidates = [t for t in self.tracks.values() if t.category == det.category]
        if not generic:
            exact = [t for t in candidates if t.signature == sig]
            if exact:
                return max(exact, key=lambda t: t.last_seen)
            return None
        # Generic description: only match if same zone (or neighbour) very recently
        recent = [t for t in candidates if t.signature == sig
                  and ts - t.last_seen <= ANON_MATCH_WINDOW]
        same_zone = [t for t in recent if t.current_zone == det.zone]
        pool = same_zone or recent
        return max(pool, key=lambda t: t.last_seen) if pool else None

    # -------------------------------------------------------------- update
    def observe(self, det: Detection, ts: datetime, frame_id: int) -> tuple[Track, dict]:
        """Attach a detection to a track. Returns (track, flags) where flags
        tells the rule engine what changed (new track, new visit, zone change)."""
        flags = {"new_track": False, "new_visit": False, "zone_changed": False}
        if det.category in ("infrastructure",):
            # Not tracked as an identity, but keep a pseudo-track per zone
            sig = f"{det.vtype}|{det.zone}"
            track = next((t for t in self.tracks.values() if t.signature == sig), None)
            if track is None:
                track = self._create(det, ts, frame_id, sig)
                flags["new_track"] = True
            else:
                self._touch(track, det, ts, frame_id)
            det.track_id = track.track_id
            return track, flags

        track = self._match(det, ts)
        if track is None:
            track = self._create(det, ts, frame_id, det.signature())
            flags["new_track"] = flags["new_visit"] = True
        else:
            gap = ts - track.last_seen
            came_back = track.last_action == "exiting" and det.action != "exiting"
            re_entry = (gap > NEW_VISIT_GAP and det.action != "exiting"
                        and (det.zone in self.entry_zones or det.action == "entering"))
            if det.category == "vehicle" and (came_back or re_entry):
                track.visits += 1
                track.visit_start = ts
                flags["new_visit"] = True
            # Dwell timer restarts on zone change. A person out of sight for a while
            # also restarts it; a parked vehicle does not (it hasn't moved).
            lost = gap > LOST_SIGHT and det.category != "vehicle"
            if det.zone != track.current_zone or lost:
                flags["zone_changed"] = det.zone != track.current_zone
                track.zone_since = ts
            self._touch(track, det, ts, frame_id)
        det.track_id = track.track_id
        return track, flags

    def _create(self, det: Detection, ts: datetime, frame_id: int, sig: str) -> Track:
        tid = self._new_id(det.category)
        track = Track(track_id=tid, category=det.category, label=det.label, signature=sig,
                      first_seen=ts, last_seen=ts, zones=[det.zone], frame_ids=[frame_id],
                      visit_start=ts, zone_since=ts, current_zone=det.zone,
                      last_action=det.action)
        self.tracks[tid] = track
        return track

    @staticmethod
    def _touch(track: Track, det: Detection, ts: datetime, frame_id: int) -> None:
        track.last_seen = ts
        track.current_zone = det.zone
        if det.zone not in track.zones:
            track.zones.append(det.zone)
        track.frame_ids.append(frame_id)
        if det.action:
            track.last_action = det.action

    # ------------------------------------------------------------- queries
    def by_category(self, category: str) -> list[Track]:
        return [t for t in self.tracks.values() if t.category == category]

    def context_note(self, track: Track) -> str:
        """Short human note used in the frame caption, e.g. '2nd visit today'."""
        if track.category == "vehicle" and track.visits > 1:
            return f"{_ordinal(track.visits)} visit today"
        if len(track.frame_ids) == 1:
            return "first sighting today"
        mins = int((track.last_seen - track.first_seen).total_seconds() // 60)
        return f"tracked for {mins} min" if mins else "seen again"


def _ordinal(n: int) -> str:
    return f"{n}{'tsnrhtdd'[(n // 10 % 10 != 1) * (n % 10 < 4) * n % 10::4]}"
