"""The Security Analyst Agent: one place that wires the pipeline together.

    telemetry + frame ──► perception ──► memory (tracks) ──► rules ──► alerts
                                 │              │                      │
                                 └──────────────┴──► frame index ◄─────┘

`process(frame)` is called once per frame as it arrives (streaming), so the
same code works for a replayed file or a live feed.
"""
from __future__ import annotations

from dataclasses import dataclass, field
from pathlib import Path
from typing import Optional

import yaml

from .index import FrameIndex
from .memory import Memory
from .models import Alert, Detection, Frame
from .perception import perceive
from .rules import RuleContext, RuleEngine

DEFAULT_CONFIG = Path(__file__).with_name("config.yaml")


@dataclass
class LogEntry:
    ts: str
    frame_id: int
    zone: str
    text: str
    category: str
    track_id: Optional[str] = None


@dataclass
class FrameResult:
    frame: Frame
    detections: list[Detection]
    caption: str
    logs: list[LogEntry] = field(default_factory=list)
    alerts: list[Alert] = field(default_factory=list)


class SecurityAgent:
    def __init__(self, config_path: Path | str = DEFAULT_CONFIG, db_path: str = ":memory:",
                 config: Optional[dict] = None):
        self.config = config or yaml.safe_load(Path(config_path).read_text())
        zones = self.config["property"]["zones"]
        entry = {z for z, v in zones.items() if v.get("entry_point")}
        self.memory = Memory(entry_zones=entry)
        self.rules = RuleEngine(self.config)
        self.index = FrameIndex(db_path)
        self.logs: list[LogEntry] = []
        self.alerts: list[Alert] = []
        self.results: list[FrameResult] = []

    # ------------------------------------------------------------------
    def process(self, frame: Frame) -> FrameResult:
        detections = perceive(frame)
        result = FrameResult(frame=frame, detections=detections, caption="")
        notes = []
        for det in detections:
            track, flags = self.memory.observe(det, frame.ts, frame.frame_id)
            if det.category in ("person", "vehicle"):
                notes.append(self.memory.context_note(track))
            else:
                notes.append("")
            ctx = RuleContext(ts=frame.ts, frame_id=frame.frame_id,
                              telemetry=frame.telemetry, det=det, track=track, flags=flags)
            result.alerts.extend(self.rules.evaluate(ctx))
            result.logs.append(self._log_line(frame, det, track))

        # telemetry-only safety rules run on every frame
        result.alerts.extend(self.rules.evaluate(
            RuleContext(ts=frame.ts, frame_id=frame.frame_id, telemetry=frame.telemetry)))

        result.caption = self._caption(frame, detections, notes)
        self.index.add_frame(frame, result.caption, detections)
        for a in result.alerts:
            self.index.add_alert(a)
        self.logs.extend(result.logs)
        self.alerts.extend(result.alerts)
        self.results.append(result)
        return result

    def run(self, frames: list[Frame]) -> list[FrameResult]:
        return [self.process(f) for f in frames]

    # ------------------------------------------------------------------
    def _zone(self, z: str) -> str:
        return self.rules.zone_label(z)

    def _log_line(self, frame: Frame, d: Detection, track) -> LogEntry:
        verb = {
            "entering": "entered via", "exiting": "left via", "parked": "parked at",
            "loitering": "loitering at", "walking": "walking near", "climbing": "climbing",
            "running": "running at", "unloading": "unloading at", "standing": "standing at",
            "carrying": "carrying items at",
        }.get(d.action or "", "spotted at" if d.category != "hazard" else "detected near")
        label = d.label[0].upper() + d.label[1:]
        text = f"{label} {verb} {self._zone(d.zone).lower()}, {frame.ts:%H:%M}."
        if d.vtype == "gate_open":
            text = f"Main gate found open, {frame.ts:%H:%M}."
        if d.category == "vehicle" and track.visits > 1 and verb == "entered via":
            text = text[:-1] + f" (visit #{track.visits} today)."
        return LogEntry(ts=frame.ts.isoformat(), frame_id=frame.frame_id, zone=d.zone,
                        text=text, category=d.category, track_id=d.track_id)

    def _caption(self, frame: Frame, dets: list[Detection], notes: list[str]) -> str:
        """Context-aware frame description: what is in view + what the agent
        remembers about it."""
        t = frame.telemetry
        head = f"{frame.ts:%H:%M} · {self._zone(t.zone)} · alt {t.altitude_m:.0f} m"
        if not dets:
            return f"{head} — nothing of interest in view."
        parts = []
        for d, n in zip(dets, notes):
            s = d.label + (f" {d.action}" if d.action else "")
            if d.zone != t.zone:
                s += f" ({self._zone(d.zone).lower()})"
            if d.track_id:
                s += f" [{d.track_id}{', ' + n if n else ''}]"
            parts.append(s)
        return f"{head} — " + "; ".join(parts) + "."

    # ------------------------------------------------------------------
    def stats(self) -> dict:
        tracks = self.memory.tracks.values()
        return {
            "frames": len(self.results),
            "detections": sum(len(r.detections) for r in self.results),
            "unique_people": sum(1 for t in tracks if t.category == "person"),
            "unique_vehicles": sum(1 for t in tracks if t.category == "vehicle"),
            "alerts": len(self.alerts),
            "critical": sum(1 for a in self.alerts if a.severity == "critical"),
            "high": sum(1 for a in self.alerts if a.severity == "high"),
        }
