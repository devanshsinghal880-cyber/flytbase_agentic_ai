"""Follow-up questions and the one-line video summary.

Two answerers share the same tools over the frame index:

* LocalAnalyst   - deterministic intent router. Always available, no API
                   key, instant. Good enough for the common questions.
* LLMAnalyst     - a language-model agent that decides which index tools to
                   call, then answers in plain language. Used when
                   LLM_API_KEY and LLM_MODEL are configured; falls back to Local on
                   any error so the demo never breaks.
"""
from __future__ import annotations

import json
import os
import re
from collections import Counter
from dataclasses import dataclass, field
from datetime import datetime, time
from typing import Optional

from .models import SEVERITY_ORDER
from .pipeline import SecurityAgent


@dataclass
class Answer:
    text: str
    rows: list[dict] = field(default_factory=list)
    source: str = "local"
    tool_calls: list[str] = field(default_factory=list)


# =================================================================== tools
class IndexTools:
    """Read-only tools over the agent's memory and frame index."""

    def __init__(self, agent: SecurityAgent):
        self.agent = agent
        self.day = agent.results[0].frame.ts.date() if agent.results else datetime.now().date()

    def _dt(self, hhmm: Optional[str]) -> Optional[datetime]:
        if not hhmm:
            return None
        h, m = map(int, hhmm.split(":"))
        return datetime.combine(self.day, time(h % 24, m))

    def search_detections(self, object: Optional[str] = None, color: Optional[str] = None,
                          zone: Optional[str] = None, start: Optional[str] = None,
                          end: Optional[str] = None, track_id: Optional[str] = None) -> list[dict]:
        rows = self.agent.index.query_detections(obj=object, color=color, zone=zone,
                                                 start=self._dt(start), end=self._dt(end),
                                                 track_id=track_id)
        return [{"time": r["ts"][11:16], "frame": r["frame_id"], "object": r["label"],
                 "action": r["action"], "zone": r["zone"], "track": r["track_id"]} for r in rows]

    def search_frames(self, text: Optional[str] = None, start: Optional[str] = None,
                      end: Optional[str] = None, zone: Optional[str] = None) -> list[dict]:
        rows = self.agent.index.query_frames(text=text, start=self._dt(start),
                                             end=self._dt(end), zone=zone)
        return [{"time": r["ts"][11:16], "frame": r["frame_id"], "zone": r["zone"],
                 "caption": r["caption"]} for r in rows]

    def list_alerts(self, kind: Optional[str] = None,
                    min_severity: Optional[str] = None) -> list[dict]:
        rows = self.agent.index.alerts(kind=kind, min_severity=min_severity)
        return [{"id": r["alert_id"], "time": r["ts"][11:16], "severity": r["severity"],
                 "type": r["kind"], "message": r["message"],
                 "recommendation": r["recommendation"], "frame": r["frame_id"]} for r in rows]

    def list_tracks(self, category: Optional[str] = None) -> list[dict]:
        out = []
        for t in self.agent.memory.tracks.values():
            if category and t.category != category:
                continue
            out.append({"track": t.track_id, "object": t.label, "category": t.category,
                        "first_seen": f"{t.first_seen:%H:%M}", "last_seen": f"{t.last_seen:%H:%M}",
                        "visits": t.visits, "sightings": len(t.frame_ids),
                        "zones": ", ".join(t.zones)})
        return out

    def stats(self) -> dict:
        return {**self.agent.stats(),
                "objects": self.agent.index.object_counts()}


TOOL_SCHEMAS = [
    {"name": "search_detections",
     "description": "Find object sightings in the frame index. Filter by object words "
                    "(e.g. 'truck', 'person', 'blue F150', 'smoke'), colour, zone id, "
                    "time window (HH:MM, 24h) or track id. Returns one row per sighting.",
     "input_schema": {"type": "object", "properties": {
         "object": {"type": "string"}, "color": {"type": "string"},
         "zone": {"type": "string", "description": "zone id like main_gate, garage, back_fence"},
         "start": {"type": "string", "description": "HH:MM"},
         "end": {"type": "string", "description": "HH:MM"},
         "track_id": {"type": "string"}}}},
    {"name": "search_frames",
     "description": "Full-text search over frame descriptions/captions, and/or list frames "
                    "in a time window or zone. Use for 'what happened between X and Y'.",
     "input_schema": {"type": "object", "properties": {
         "text": {"type": "string"}, "start": {"type": "string"}, "end": {"type": "string"},
         "zone": {"type": "string"}}}},
    {"name": "list_alerts",
     "description": "List alerts raised today, optionally filtered by kind (security/safety) "
                    "or minimum severity (info, low, medium, high, critical).",
     "input_schema": {"type": "object", "properties": {
         "kind": {"type": "string", "enum": ["security", "safety"]},
         "min_severity": {"type": "string",
                          "enum": ["info", "low", "medium", "high", "critical"]}}}},
    {"name": "list_tracks",
     "description": "List unique objects the agent tracked across the day (re-identified "
                    "across frames) with first/last seen, number of visits and zones.",
     "input_schema": {"type": "object", "properties": {
         "category": {"type": "string", "enum": ["person", "vehicle", "hazard", "object"]}}}},
    {"name": "stats", "description": "Overall counts: frames, detections, unique objects, "
                                     "alerts.", "input_schema": {"type": "object", "properties": {}}},
]


# ============================================================== summaries
def local_summary(agent: SecurityAgent) -> str:
    s = agent.stats()
    crit = [a for a in agent.alerts if a.severity in ("critical", "high")]
    crit.sort(key=lambda a: (-SEVERITY_ORDER[a.severity], a.ts))
    vehicles = [t for t in agent.memory.tracks.values() if t.category == "vehicle"]
    repeat = [t for t in vehicles if t.visits > 1]
    bits = []
    for a in crit[:3]:
        what = {"perimeter_breach": "a fence intrusion", "fire_smoke": "smoke at the warehouse"
                if a.zone == "warehouse" else "smoke", "loitering": "night-time loitering at the "
                + a.zone.replace("_", " "), "watchlist_match": "a watchlisted vehicle",
                "low_battery": "a low-battery return"}.get(a.rule, a.rule.replace("_", " "))
        bits.append(f"{what} ({a.ts:%H:%M})")
    extra = ""
    if repeat:
        t = repeat[0]
        extra = f", and the {t.label} came in {t.visits} times"
    return (f"Across {s['frames']} frames the drone tracked {s['unique_people']} people and "
            f"{s['unique_vehicles']} vehicles; the key incidents were "
            f"{', '.join(bits) if bits else 'none'}{extra}.")


# ========================================================== local analyst
ZONE_WORDS = {"main gate": "main_gate", "gate": "main_gate", "garage": "garage",
              "driveway": "driveway", "parking": "parking_lot", "office": "office",
              "warehouse": "warehouse", "loading dock": "loading_dock",
              "back fence": "back_fence", "fence": "back_fence",
              "north perimeter": "north_perimeter", "perimeter": "north_perimeter"}
TIME_RX = re.compile(r"(\d{1,2})(?::(\d{2}))?\s*(am|pm)?", re.I)


def _parse_time(tok: str) -> Optional[str]:
    m = TIME_RX.fullmatch(tok.strip())
    if not m:
        return None
    h, mi, ap = int(m.group(1)), int(m.group(2) or 0), (m.group(3) or "").lower()
    if ap == "pm" and h < 12:
        h += 12
    if ap == "am" and h == 12:
        h = 0
    return f"{h:02d}:{mi:02d}" if h < 24 else None


def _time_window(q: str) -> tuple[Optional[str], Optional[str]]:
    ql = q.lower()
    m = re.search(r"between\s+([\d:apm ]+?)\s+(?:and|to|-)\s+([\d:apm ]+)", ql)
    if m:
        return _parse_time(m.group(1)), _parse_time(m.group(2))
    m = re.search(r"(?:after|since)\s+([\d:]+\s*(?:am|pm)?)", ql)
    if m:
        return _parse_time(m.group(1)), "23:59"
    m = re.search(r"before\s+([\d:]+\s*(?:am|pm)?)", ql)
    if m:
        return "00:00", _parse_time(m.group(1))
    if "midnight" in ql or "night" in ql:
        return None, None  # handled separately (wraps over midnight)
    if "morning" in ql:
        return "05:00", "12:00"
    if "afternoon" in ql:
        return "12:00", "17:00"
    if "evening" in ql:
        return "17:00", "22:00"
    return None, None


OBJECT_WORDS = ["truck", "pickup", "f150", "van", "car", "sedan", "tesla", "camry", "ford",
                "toyota", "person", "people", "vehicle", "smoke", "fire", "bag", "forklift",
                "guard", "hoodie", "jacket"]
COLOR_WORDS = ["black", "white", "grey", "gray", "silver", "red", "blue", "green", "dark", "navy"]


class LocalAnalyst:
    def __init__(self, agent: SecurityAgent):
        self.agent = agent
        self.tools = IndexTools(agent)

    def _object_phrase(self, q: str) -> Optional[str]:
        words = re.findall(r"[a-z0-9]+", q.lower())
        keep = [w for w in words if w in OBJECT_WORDS or w in COLOR_WORDS]
        return " ".join("grey" if w == "gray" else w for w in keep) or None

    def answer(self, q: str) -> Answer:
        ql = q.lower().strip()
        zone = next((ZONE_WORDS[z] for z in sorted(ZONE_WORDS, key=len, reverse=True)
                     if z in ql), None)
        start, end = _time_window(ql)
        obj = self._object_phrase(ql)
        night = "night" in ql or "midnight" in ql

        if re.search(r"\b(summar|overview|what happened today|recap)", ql):
            return Answer(local_summary(self.agent))

        if re.search(r"\b(recommend|should i|what to do|next step|action)", ql):
            rows = self.tools.list_alerts(min_severity="medium")
            rows.sort(key=lambda r: (-SEVERITY_ORDER[r["severity"]], r["time"]))
            text = "\n".join(f"- [{r['severity'].upper()}] {r['time']} {r['message']} → "
                             f"{r['recommendation']}" for r in rows) or "Nothing needs action."
            return Answer("Recommended actions, most serious first:\n" + text, rows)

        if "alert" in ql or "incident" in ql or "emergenc" in ql or "safety" in ql:
            kind = "safety" if "safety" in ql else ("security" if "security" in ql else None)
            sev = "critical" if "critical" in ql else ("high" if "high" in ql or
                                                         "serious" in ql else None)
            rows = self.tools.list_alerts(kind=kind, min_severity=sev)
            if night:
                rows = [r for r in rows if r["time"] >= "22:00" or r["time"] < "05:00"]
            text = f"{len(rows)} alert(s)" + (f" ({kind})" if kind else "") + ":\n" + \
                "\n".join(f"- [{r['severity'].upper()}] {r['message']}" for r in rows)
            return Answer(text, rows)

        if re.search(r"how many times|how often|enter(ed)? (twice|again)|visits?", ql) and obj:
            tracks = [t for t in self.tools.list_tracks()
                      if all(w in (t["object"].lower() + " " + t["category"]).replace("-", "")
                             for w in obj.split() if w not in ("vehicle",))]
            if not tracks:
                return Answer(f"I have no tracked object matching '{obj}' today.")
            lines = [f"- {t['object']} ({t['track']}): {t['visits']} visit(s), "
                     f"{t['sightings']} sightings, first {t['first_seen']}, last "
                     f"{t['last_seen']}" for t in tracks]
            return Answer("\n".join(lines), tracks)

        if re.search(r"what (objects|things|did you see)|which objects|objects (were|in)|"
                     r"what was (seen|in the video)|list (all )?objects", ql):
            tracks = self.tools.list_tracks()
            by_cat = Counter(t["category"] for t in tracks)
            names = sorted({t["object"] for t in tracks if t["category"] == "vehicle"})
            text = (f"I tracked {len(tracks)} unique objects: {by_cat.get('person', 0)} people, "
                    f"{by_cat.get('vehicle', 0)} vehicles ({', '.join(names)}), "
                    f"{by_cat.get('hazard', 0)} hazards and {by_cat.get('object', 0)} other "
                    f"objects.")
            return Answer(text, tracks)

        if obj or zone or start or night:
            rows = self.tools.search_detections(object=obj, zone=zone, start=start, end=end)
            if night:
                rows = [r for r in rows if r["time"] >= "22:00" or r["time"] < "05:00"]
            if not rows:
                return Answer("No matching events in the index.")
            desc = " ".join(x for x in [obj and f"'{obj}'", zone and f"at {zone}",
                                        start and f"from {start} to {end}",
                                        night and "at night"] if x)
            text = f"{len(rows)} matching event(s) {desc}:\n" + "\n".join(
                f"- {r['time']} {r['object']} {r['action'] or ''} @ {r['zone']} "
                f"(frame {r['frame']}, {r['track']})" for r in rows[:25])
            return Answer(text, rows)

        rows = self.tools.search_frames(text=q)
        if rows:
            return Answer(f"Frames mentioning that ({len(rows)}):\n" +
                          "\n".join(f"- {r['caption']}" for r in rows[:15]), rows)
        return Answer("I couldn't map that to the index. Try: 'show all truck events', "
                      "'how many times did the blue F150 enter?', 'alerts at night', "
                      "'what happened between 19:00 and 20:00?'")


# ============================================================== LLM analyst
SYSTEM = """You are the security analyst agent for a property watched by a docked patrol drone.
You answer the operator's follow-up questions using ONLY the tools, which read today's
frame index, tracked objects and alerts. Call tools before answering; never invent
events. Times are 24h local. Be concise: lead with the direct answer, then cite times,
frames and track ids as evidence. When asked what to do, give concrete security
recommendations. Zone ids: dock, main_gate, driveway, garage, parking_lot, office,
warehouse, loading_dock, back_fence, north_perimeter."""

MODEL = os.environ.get("LLM_MODEL", "")  # model id comes from deployment secrets


class LLMAnalyst:
    def __init__(self, agent: SecurityAgent, api_key: Optional[str] = None,
                 model: Optional[str] = None):
        import anthropic  # provider SDK
        self.model = model or MODEL
        self.client = anthropic.Anthropic(api_key=api_key) if api_key else anthropic.Anthropic()
        self.tools = IndexTools(agent)
        self.local = LocalAnalyst(agent)
        self.history: list[dict] = []

    def _call(self, messages):
        # Server-side fallbacks: if a request is declined by a safety classifier
        # the API retries on a fallback model instead of failing the demo.
        return self.client.beta.messages.create(
            model=self.model, max_tokens=4000, system=SYSTEM, tools=TOOL_SCHEMAS,
            messages=messages, output_config={"effort": "low"},
            betas=["server-side-fallback-2026-07-01"], fallbacks="default")

    def answer(self, q: str, max_steps: int = 6) -> Answer:
        messages = self.history + [{"role": "user", "content": q}]
        calls: list[str] = []
        last_rows: list = []
        try:
            for _ in range(max_steps):
                resp = self._call(messages)
                messages.append({"role": "assistant", "content": resp.content})
                if resp.stop_reason == "refusal":
                    raise RuntimeError("refused")
                uses = [b for b in resp.content if b.type == "tool_use"]
                if not uses:
                    text = "".join(b.text for b in resp.content if b.type == "text").strip()
                    self.history = messages[-12:]  # short rolling memory for follow-ups
                    if self.history and self.history[0]["role"] != "user":
                        self.history = self.history[1:]
                    return Answer(text, last_rows if isinstance(last_rows, list) else [],
                                  source="llm", tool_calls=calls)
                results = []
                for u in uses:
                    fn = getattr(self.tools, u.name, None)
                    try:
                        out = fn(**(u.input or {})) if fn else {"error": "unknown tool"}
                        err = False
                    except Exception as e:  # bad args from the model
                        out, err = {"error": str(e)}, True
                    calls.append(f"{u.name}({json.dumps(u.input)})")
                    if isinstance(out, list) and out:
                        last_rows = out
                    results.append({"type": "tool_result", "tool_use_id": u.id,
                                    "content": json.dumps(out, default=str)[:20000],
                                    "is_error": err})
                messages.append({"role": "user", "content": results})
            raise RuntimeError("too many steps")
        except Exception as e:  # network, auth, refusal: never break the demo
            ans = self.local.answer(q)
            ans.source = f"local (LLM unavailable: {type(e).__name__})"
            return ans

    def summary(self) -> str:
        facts = {"stats": self.tools.stats(), "alerts": self.tools.list_alerts(),
                 "tracks": self.tools.list_tracks()}
        try:
            resp = self.client.beta.messages.create(
                model=self.model, max_tokens=1000, output_config={"effort": "low"},
                betas=["server-side-fallback-2026-07-01"], fallbacks="default",
                messages=[{"role": "user", "content":
                           "Write ONE sentence (max 40 words) summarising this drone "
                           "patrol day for the property owner, naming the most important "
                           "incidents with times. Facts:\n" + json.dumps(facts, default=str)}])
            text = "".join(b.text for b in resp.content if b.type == "text").strip()
            return text or local_summary(self.tools.agent)
        except Exception:
            return local_summary(self.tools.agent)


def make_analyst(agent: SecurityAgent, api_key: Optional[str] = None):
    key = api_key or os.environ.get("LLM_API_KEY")
    if key and MODEL:
        try:
            return LLMAnalyst(agent, key)
        except Exception:
            pass
    return LocalAnalyst(agent)
