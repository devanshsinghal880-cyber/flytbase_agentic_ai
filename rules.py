"""Rule engine: decides when something needs a human right now.

Every rule is a small function: (context) -> optional Alert. Rules are
configured in config.yaml (zones, thresholds, cooldowns), so a property
owner can tune them without code changes. A cooldown per (rule, subject)
stops the same loiterer from paging the guard every 30 seconds.
"""
from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Callable, Optional

from .memory import _ordinal
from .models import SEVERITY_ORDER, Alert, Detection, Telemetry, Track


def cap(s: str) -> str:
    return s[:1].upper() + s[1:]


def _t(s: str) -> time:
    h, m = s.split(":")
    return time(int(h), int(m))


def in_window(ts: datetime, start: str, end: str) -> bool:
    s, e, now = _t(start), _t(end), ts.time()
    return s <= now < e if s <= e else (now >= s or now < e)


@dataclass
class RuleContext:
    ts: datetime
    frame_id: int
    telemetry: Telemetry
    det: Optional[Detection] = None
    track: Optional[Track] = None
    flags: Optional[dict] = None


class RuleEngine:
    def __init__(self, config: dict):
        self.cfg = config
        self.rules_cfg = config["rules"]
        self.prop = config["property"]
        self.zones = self.prop["zones"]
        self._last_fired: dict[tuple, datetime] = {}
        self._n = 0
        self.detection_rules: list[Callable[[RuleContext], Optional[Alert]]] = [
            self.perimeter_breach, self.fire_smoke, self.loitering, self.night_person,
            self.watchlist_match, self.after_hours_vehicle, self.repeat_vehicle,
            self.restricted_parking, self.gate_open_night, self.unattended_object,
        ]
        self.telemetry_rules = [self.low_battery, self.high_wind]

    # ------------------------------------------------------------ helpers
    def is_night(self, ts: datetime) -> bool:
        return in_window(ts, self.prop["night_start"], self.prop["night_end"])

    def after_hours(self, ts: datetime) -> bool:
        start, end = self.prop["business_hours"]
        return not in_window(ts, start, end)

    def zone_label(self, zone: str) -> str:
        return self.zones.get(zone, {}).get("label", zone.replace("_", " ").title())

    def _enabled(self, name: str) -> bool:
        return self.rules_cfg.get(name, {}).get("enabled", False)

    def _cooldown_ok(self, name: str, subject: str, ts: datetime) -> bool:
        mins = self.rules_cfg.get(name, {}).get("cooldown_minutes")
        key = (name, subject)
        last = self._last_fired.get(key)
        if last is not None and (mins is None or ts - last < timedelta(minutes=mins)):
            return False
        self._last_fired[key] = ts
        return True

    def _alert(self, ctx: RuleContext, rule: str, kind: str, severity: str,
               message: str, recommendation: str, zone: str) -> Alert:
        return Alert(alert_id="", ts=ctx.ts, rule=rule, kind=kind,
                     severity=severity, message=message, recommendation=recommendation,
                     zone=zone, frame_id=ctx.frame_id,
                     track_id=ctx.track.track_id if ctx.track else None)

    def _matches(self, entries: list[dict], sig: str, ts: datetime) -> Optional[dict]:
        for e in entries or []:
            needles = e["signature_contains"].split("|")
            if all(n in sig for n in needles):
                win = e.get("window")
                if win and not in_window(ts, win[0], win[1]):
                    continue
                return e
        return None

    # -------------------------------------------------------------- entry
    def evaluate(self, ctx: RuleContext) -> list[Alert]:
        rules = self.detection_rules if ctx.det else self.telemetry_rules
        out = []
        for rule in rules:
            alert = rule(ctx)
            if alert:
                out.append(alert)
        # A specific high-severity alert makes the generic "person at night" noise
        if any(SEVERITY_ORDER[a.severity] >= 3 for a in out):
            out = [a for a in out if a.rule != "night_person"]
        for a in out:
            self._n += 1
            a.alert_id = f"A{self._n:03d}"
        return out

    # ----------------------------------------------------- security rules
    def perimeter_breach(self, ctx):
        d = ctx.det
        if not self._enabled("perimeter_breach") or d.category != "person":
            return None
        if d.action in self.rules_cfg["perimeter_breach"]["actions"]:
            if not self._cooldown_ok("perimeter_breach", ctx.track.track_id, ctx.ts):
                return None
            z = self.zone_label(d.zone)
            return self._alert(ctx, "perimeter_breach", "security", "critical",
                               f"Possible intrusion: {d.label} {d.action} at {z}, {ctx.ts:%H:%M}.",
                               "Dispatch guard to the spot now, keep drone overhead with "
                               "spotlight, and call police if entry is confirmed.", d.zone)
        return None

    def loitering(self, ctx):
        d, t, cfg = ctx.det, ctx.track, self.rules_cfg.get("loitering", {})
        if not self._enabled("loitering") or d.category != "person":
            return None
        if d.zone not in cfg["zones"]:
            return None
        if "security guard" in d.attributes:
            return None
        dwell = t.dwell_seconds(ctx.ts)
        if dwell < cfg["min_dwell_seconds"] and d.action != "loitering":
            return None
        if d.action == "loitering" and dwell < 60 and not self.is_night(ctx.ts):
            return None   # daytime: need at least a minute of evidence
        if not self._cooldown_ok("loitering", f"{t.track_id}:{d.zone}", ctx.ts):
            return None
        night = self.is_night(ctx.ts)
        mins = max(1, int(dwell // 60))
        z = self.zone_label(d.zone)
        return self._alert(ctx, "loitering", "security", "high" if night else "medium",
                           f"Person loitering at {z}, {ctx.ts:%H:%M} (~{mins} min).",
                           ("Night-time loitering: hover drone with spotlight, play "
                            "audio warning, notify on-site guard." if night else
                            "Ask a guard to check on the person; keep tracking."), d.zone)

    def night_person(self, ctx):
        d, t = ctx.det, ctx.track
        if not self._enabled("night_person") or d.category != "person":
            return None
        if not self.is_night(ctx.ts) or "security guard" in d.attributes:
            return None
        if not ctx.flags.get("new_track"):
            return None
        if not self._cooldown_ok("night_person", d.zone, ctx.ts):
            return None
        z = self.zone_label(d.zone)
        return self._alert(ctx, "night_person", "security", "medium",
                           f"Unidentified person at {z} during night hours, {ctx.ts:%H:%M}.",
                           "Verify identity on the live feed; keep the drone tracking.",
                           d.zone)

    def watchlist_match(self, ctx):
        d = ctx.det
        if not self._enabled("watchlist_match") or d.category != "vehicle":
            return None
        hit = self._matches(self.cfg.get("watchlist"), ctx.track.signature, ctx.ts)
        if not hit or not self._cooldown_ok("watchlist_match", ctx.track.track_id, ctx.ts):
            return None
        return self._alert(ctx, "watchlist_match", "security", "high",
                           f"Watchlist vehicle: {d.label} at {self.zone_label(d.zone)}, "
                           f"{ctx.ts:%H:%M} ({hit.get('note', '')}).",
                           "Capture plate close-up with the drone and share with the guard.",
                           d.zone)

    def after_hours_vehicle(self, ctx):
        d, t = ctx.det, ctx.track
        if not self._enabled("after_hours_vehicle") or d.category != "vehicle":
            return None
        if not self.after_hours(ctx.ts) or not ctx.flags.get("new_visit"):
            return None
        if self._matches(self.cfg.get("whitelist"), t.signature, ctx.ts):
            return None
        if not self._cooldown_ok("after_hours_vehicle", t.track_id, ctx.ts):
            return None
        sev = "high" if self.is_night(ctx.ts) else "medium"
        extra = f" This is its {_ordinal(t.visits)} visit today." if t.visits > 1 else ""
        return self._alert(ctx, "after_hours_vehicle", "security", sev,
                           f"{cap(d.label)} arrived after hours at "
                           f"{self.zone_label(d.zone)}, {ctx.ts:%H:%M}.{extra}",
                           "Confirm with the owner whether this vehicle is expected; "
                           "record plate.", d.zone)

    def repeat_vehicle(self, ctx):
        d, t = ctx.det, ctx.track
        if not self._enabled("repeat_vehicle") or d.category != "vehicle":
            return None
        need = self.rules_cfg["repeat_vehicle"]["min_visits"]
        if not ctx.flags.get("new_visit") or t.visits < need:
            return None
        if self._matches(self.cfg.get("whitelist"), t.signature, ctx.ts):
            return None
        word = {2: "twice", 3: "three times"}.get(t.visits, f"{t.visits} times")
        return self._alert(ctx, "repeat_vehicle", "security", "low",
                           f"{cap(d.label)} entered {word} today "
                           f"(latest {ctx.ts:%H:%M}).",
                           "Review earlier visits in the frame index; flag if not a known "
                           "staff vehicle.", d.zone)

    def restricted_parking(self, ctx):
        d, t = ctx.det, ctx.track
        cfg = self.rules_cfg.get("restricted_parking", {})
        if not self._enabled("restricted_parking") or d.category != "vehicle":
            return None
        if not self.zones.get(d.zone, {}).get("restricted"):
            return None
        if self._matches(self.cfg.get("whitelist"), t.signature, ctx.ts):
            return None
        if t.dwell_seconds(ctx.ts) < cfg["min_dwell_seconds"]:
            return None
        if not self._cooldown_ok("restricted_parking", f"{t.track_id}:{d.zone}", ctx.ts):
            return None
        mins = int(t.dwell_seconds(ctx.ts) // 60)
        return self._alert(ctx, "restricted_parking", "security", "medium",
                           f"{cap(d.label)} stationary in restricted "
                           f"{self.zone_label(d.zone)} for {mins} min, {ctx.ts:%H:%M}.",
                           "Check whether a delivery is scheduled; otherwise ask the "
                           "driver to move.", d.zone)

    def gate_open_night(self, ctx):
        d = ctx.det
        if not self._enabled("gate_open_night") or d.vtype != "gate_open":
            return None
        if not self.after_hours(ctx.ts):
            return None
        if not self._cooldown_ok("gate_open_night", "main_gate", ctx.ts):
            return None
        return self._alert(ctx, "gate_open_night", "security", "medium",
                           f"Main gate left open after hours, {ctx.ts:%H:%M}.",
                           "Close gate remotely or send guard; review who left it open.",
                           "main_gate")

    def unattended_object(self, ctx):
        d = ctx.det
        if not self._enabled("unattended_object") or not (d.vtype or "").startswith("unattended"):
            return None
        if not self._cooldown_ok("unattended_object", d.zone, ctx.ts):
            return None
        return self._alert(ctx, "unattended_object", "security", "medium",
                           f"Unattended {d.vtype.split('_')[1]} at "
                           f"{self.zone_label(d.zone)}, {ctx.ts:%H:%M}.",
                           "Keep people away and have a guard inspect it.", d.zone)

    # ------------------------------------------------------- safety rules
    def fire_smoke(self, ctx):
        d = ctx.det
        if not self._enabled("fire_smoke") or d.category != "hazard":
            return None
        if d.vtype not in ("smoke", "fire", "sparks"):
            return None
        if not self._cooldown_ok("fire_smoke", d.zone, ctx.ts):
            return None
        return self._alert(ctx, "fire_smoke", "safety", "critical",
                           f"{d.vtype.capitalize()} detected near "
                           f"{self.zone_label(d.zone)}, {ctx.ts:%H:%M}.",
                           "Call the fire brigade, trigger site alarm, and hold the drone "
                           "upwind to stream the scene.", d.zone)

    def low_battery(self, ctx):
        tel, cfg = ctx.telemetry, self.rules_cfg.get("low_battery", {})
        if not self._enabled("low_battery") or tel.battery_pct >= cfg["threshold_pct"]:
            return None
        if not self._cooldown_ok("low_battery", "drone", ctx.ts):
            return None
        return self._alert(ctx, "low_battery", "safety", "high",
                           f"Drone battery at {tel.battery_pct:.0f}% over "
                           f"{self.zone_label(tel.zone)}, {ctx.ts:%H:%M}.",
                           "Return to dock now; coverage gap until recharge.", tel.zone)

    def high_wind(self, ctx):
        tel, cfg = ctx.telemetry, self.rules_cfg.get("high_wind", {})
        if not self._enabled("high_wind") or tel.wind_mps < cfg["threshold_mps"]:
            return None
        if not self._cooldown_ok("high_wind", "drone", ctx.ts):
            return None
        return self._alert(ctx, "high_wind", "safety", "medium",
                           f"High wind {tel.wind_mps:.0f} m/s at {tel.altitude_m:.0f} m, "
                           f"{ctx.ts:%H:%M}.",
                           "Lower altitude or pause patrol until wind drops.", tel.zone)
