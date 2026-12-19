"""Simulated drone feed: one full day of patrol frames + telemetry.

The assignment allows simulated frames as text ("Frame 1: blue truck at
gate") and telemetry ("Time 00:01, location: gate"). This module generates
a realistic day for a logistics yard: routine patrol frames every 20 minutes
plus scripted incidents (night loitering, fence intrusion, smoke, a repeat
vehicle, low battery, high wind...). It is deterministic (seeded) so tests
and the demo always see the same day.

It also parses the plain-text format, so anyone can paste their own feed.
"""
from __future__ import annotations

import json
import random
import re
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Iterable, Optional

import yaml

from .models import Frame, Telemetry

CONFIG = yaml.safe_load(Path(__file__).with_name("config.yaml").read_text())
ZONES = CONFIG["property"]["zones"]
PATROL_ORDER = ["main_gate", "driveway", "garage", "parking_lot", "office",
                "warehouse", "loading_dock", "back_fence", "north_perimeter"]

# (HH:MM, zone, description, telemetry overrides)
SCRIPT: list[tuple[str, str, str, dict]] = [
    ("00:01", "main_gate", "Person in dark hoodie standing at main gate, looking through the bars", {}),
    ("00:02", "main_gate", "Person in dark hoodie loitering at main gate", {}),
    ("00:03", "main_gate", "Person in dark hoodie pacing near main gate", {}),
    ("00:04", "main_gate", "Person in dark hoodie still loitering at main gate", {}),
    ("00:06", "main_gate", "Person in dark hoodie walking away from main gate", {}),
    ("02:30", "back_fence", "Person climbing back fence using a ladder", {}),
    ("02:31", "warehouse", "Person running towards warehouse", {}),
    ("02:34", "warehouse", "Security guard in navy uniform walking at warehouse", {}),
    ("07:45", "loading_dock", "White van entering loading dock", {}),
    ("07:52", "loading_dock", "White van unloading at loading dock, two workers carrying boxes", {}),
    ("08:05", "main_gate", "White van exiting via main gate", {}),
    ("08:10", "main_gate", "Blue Ford F150 pickup entering through main gate", {}),
    ("08:12", "driveway", "Blue Ford F150 pickup on driveway", {}),
    ("08:15", "garage", "Blue Ford F150 parked at garage", {}),
    ("09:00", "office", "Two people walking to office entrance", {}),
    ("10:30", "parking_lot", "Silver Toyota Camry parked in parking lot", {}),
    ("12:00", "garage", "Blue Ford F150 parked at garage; man in red jacket carrying boxes", {}),
    ("13:15", "warehouse", "Thin smoke rising near warehouse roof", {}),
    ("13:16", "warehouse", "Smoke near warehouse, worker running", {}),
    ("14:10", "office", "Unattended bag near office entrance", {}),
    ("15:00", "north_perimeter", "No activity at north perimeter", {"battery_pct": 18}),
    ("16:20", "back_fence", "All clear at back fence", {"wind_mps": 14}),
    ("17:30", "main_gate", "Blue Ford F150 pickup exiting via main gate", {}),
    ("18:00", "office", "Group of workers leaving office", {}),
    ("19:00", "loading_dock", "Grey sedan parked at loading dock", {}),
    ("19:05", "loading_dock", "Grey sedan still parked at loading dock, engine idling", {}),
    ("19:12", "loading_dock", "Grey sedan parked at loading dock, nobody inside", {}),
    ("20:30", "parking_lot", "Black Tesla Model 3 parked in parking lot", {}),
    ("21:40", "main_gate", "Blue Ford F150 pickup entering through main gate", {}),
    ("21:42", "garage", "Blue Ford F150 parked at garage", {}),
    ("23:20", "main_gate", "Main gate left open, no people visible", {}),
    ("23:50", "north_perimeter", "Fox crossing north perimeter, no other movement", {}),
]

DAY_ROUTINE = {
    "office": ["Two people walking to office entrance", "Worker standing at office entrance",
               "No activity at office"],
    "parking_lot": ["Silver Toyota Camry parked in parking lot", "No activity in parking lot"],
    "warehouse": ["Forklift moving inside warehouse", "Worker carrying boxes at warehouse"],
    "loading_dock": ["No activity at loading dock"],
}


def _telemetry(ts: datetime, zone: str, rng: random.Random, battery: float,
               overrides: Optional[dict] = None) -> Telemetry:
    z = ZONES.get(zone, {"x": 0, "y": 0})
    tel = Telemetry(ts=ts, zone=zone, x=z["x"] + rng.uniform(-4, 4), y=z["y"] + rng.uniform(-4, 4),
                    altitude_m=round(rng.uniform(32, 45), 1), battery_pct=round(battery, 1),
                    wind_mps=round(rng.uniform(2, 7), 1), heading_deg=round(rng.uniform(0, 359)))
    for k, v in (overrides or {}).items():
        setattr(tel, k, v)
    return tel


def generate_day(day: date = date(2026, 12, 18), seed: int = 7,
                 patrol_minutes: int = 20) -> list[Frame]:
    rng = random.Random(seed)
    start = datetime(day.year, day.month, day.day)
    items: list[tuple[datetime, str, str, dict]] = []
    for hhmm, zone, desc, ov in SCRIPT:
        h, m = map(int, hhmm.split(":"))
        items.append((start + timedelta(hours=h, minutes=m), zone, desc, ov))
    scripted_minutes = {it[0] for it in items}

    t, i = start + timedelta(minutes=10), 0
    while t < start + timedelta(days=1):
        if all(abs((t - s).total_seconds()) > 180 for s in scripted_minutes):
            zone = PATROL_ORDER[i % len(PATROL_ORDER)]
            daytime = 8 <= t.hour < 18
            if daytime and zone in DAY_ROUTINE and rng.random() < 0.6:
                desc = rng.choice(DAY_ROUTINE[zone])
            else:
                desc = f"No activity at {ZONES[zone]['label'].lower()}"
            items.append((t, zone, desc, {}))
        t += timedelta(minutes=patrol_minutes)
        i += 1

    items.sort(key=lambda x: x[0])
    frames, battery = [], 100.0
    for n, (ts, zone, desc, ov) in enumerate(items, start=1):
        battery = battery - rng.uniform(1.5, 3.0)
        if battery < 30:
            battery = 100.0  # docked and recharged between sorties
        frames.append(Frame(frame_id=n, ts=ts, description=desc,
                            telemetry=_telemetry(ts, zone, rng, battery, ov)))
    return frames


# ---------------------------------------------------------------- text feed
TIME_RE = re.compile(r"\b(\d{1,2}):(\d{2})\b")
LOC_RE = re.compile(r"location\s*[:=]\s*([\w ]+?)\s*(?:,|\||$)", re.I)
BAT_RE = re.compile(r"battery\s*[:=]?\s*(\d+(?:\.\d+)?)\s*%", re.I)
WIND_RE = re.compile(r"wind\s*[:=]?\s*(\d+(?:\.\d+)?)\s*m/?s", re.I)
ALT_RE = re.compile(r"alt(?:itude)?\s*[:=]?\s*(\d+(?:\.\d+)?)\s*m", re.I)


def parse_text_feed(text: str, day: date = date(2026, 12, 18)) -> list[Frame]:
    """Parse free-form lines, one frame per line. All of these work:
        Frame 1: blue truck at gate
        Time 00:01, location: gate | person loitering
        Frame 7: Time 15:00, location: back fence, battery 18% | All clear
    Lines without a time get one minute after the previous frame.
    """
    from .perception import _find_zone
    frames, rng = [], random.Random(1)
    last = datetime(day.year, day.month, day.day, 0, 0)
    for n, raw in enumerate(l.strip() for l in text.splitlines() if l.strip()):
        meta, desc = (raw.split("|", 1) + [""])[:2] if "|" in raw else (raw, "")
        fid_m = re.match(r"\s*frame\s*(\d+)\s*[:\-]?\s*", meta, re.I)
        fid = int(fid_m.group(1)) if fid_m else n + 1
        tm = TIME_RE.search(meta)
        ts = (datetime(day.year, day.month, day.day, int(tm.group(1)) % 24, int(tm.group(2)))
              if tm else last + timedelta(minutes=1))
        last = ts
        if not desc:  # description is whatever is left after stripping metadata
            desc = meta[fid_m.end():] if fid_m else meta
            desc = re.sub(r"time\s*\d{1,2}:\d{2}\s*,?|\b\d{1,2}:\d{2}\b\s*,?", "", desc, flags=re.I)
            desc = LOC_RE.sub("", desc)
            for rx in (BAT_RE, WIND_RE, ALT_RE):
                desc = rx.sub("", desc)
        desc = desc.strip(" ,|-:")
        loc = LOC_RE.search(meta)
        zone = _find_zone(loc.group(1).replace("_", " ") if loc else desc, "main_gate")
        ov = {}
        for rx, key in ((BAT_RE, "battery_pct"), (WIND_RE, "wind_mps"), (ALT_RE, "altitude_m")):
            mm = rx.search(raw)
            if mm:
                ov[key] = float(mm.group(1))
        frames.append(Frame(frame_id=fid, ts=ts, description=desc,
                            telemetry=_telemetry(ts, zone, rng, max(40, 95 - n), ov)))
    frames.sort(key=lambda f: f.ts)
    return frames


def to_text_feed(frames: Iterable[Frame]) -> str:
    return "\n".join(
        f"Frame {f.frame_id}: Time {f.ts:%H:%M}, location: {f.telemetry.zone}, "
        f"alt {f.telemetry.altitude_m}m, battery {f.telemetry.battery_pct:.0f}% | {f.description}"
        for f in frames)


def to_json(frames: Iterable[Frame]) -> str:
    return json.dumps([{
        "frame_id": f.frame_id, "ts": f.ts.isoformat(), "description": f.description,
        "telemetry": {k: (v.isoformat() if isinstance(v, datetime) else v)
                      for k, v in vars(f.telemetry).items()}} for f in frames], indent=1)
