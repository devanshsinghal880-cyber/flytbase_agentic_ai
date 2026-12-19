"""Perception: turn a frame description into structured detections.

In production this layer is a detector + VLM running on real pixels
(e.g. YOLO for boxes, a VLM for attributes like colour/make). In this
prototype the "camera" already gives us a text caption, so perception is a
deterministic parser over that caption. Keeping the output schema identical
to what a VLM would emit means the rest of the agent does not care which
one is plugged in.
"""
from __future__ import annotations

import re
from typing import Optional

from .models import Detection, Frame

COLORS = ["black", "white", "grey", "gray", "silver", "red", "blue", "green",
          "yellow", "orange", "brown", "maroon", "navy", "dark"]

# make -> list of (model regex, canonical model, vehicle type)
MAKES = {
    "ford": [(r"f[- ]?150", "F150", "pickup"), (r"transit", "Transit", "van"),
             (r"mustang", "Mustang", "sedan")],
    "toyota": [(r"camry", "Camry", "sedan"), (r"hilux", "Hilux", "pickup"),
               (r"innova", "Innova", "suv")],
    "tesla": [(r"model ?3", "Model 3", "sedan"), (r"model ?y", "Model Y", "suv")],
    "honda": [(r"city", "City", "sedan"), (r"civic", "Civic", "sedan")],
    "mahindra": [(r"thar", "Thar", "suv"), (r"bolero", "Bolero", "pickup")],
    "tata": [(r"ace", "Ace", "truck"), (r"nexon", "Nexon", "suv")],
}

# word -> normalised vehicle type
VEHICLE_WORDS = {
    "pickup truck": "pickup", "pickup": "pickup", "truck": "truck", "lorry": "truck",
    "van": "van", "sedan": "sedan", "car": "car", "suv": "suv", "jeep": "suv",
    "motorcycle": "motorcycle", "motorbike": "motorcycle", "bike": "motorcycle",
    "scooter": "motorcycle", "bicycle": "bicycle", "forklift": "forklift",
}
# Types that a user saying "truck" probably also means.
TRUCK_FAMILY = {"pickup", "truck"}

PERSON_WORDS = {
    "person": 1, "man": 1, "woman": 1, "guard": 1, "worker": 1, "intruder": 1,
    "individual": 1, "people": 2, "men": 2, "women": 2, "workers": 2, "group": 3,
}
NUMBER_WORDS = {"one": 1, "two": 2, "three": 3, "four": 4, "five": 5, "six": 6}

ACTIONS = {
    "loitering": "loitering", "lingering": "loitering", "standing": "standing",
    "waiting": "standing", "pacing": "loitering", "walking": "walking",
    "running": "running", "climbing": "climbing", "jumping": "jumping",
    "cutting": "cutting", "crawling": "crawling", "breaking": "breaking",
    "carrying": "carrying", "entering": "entering", "enters": "entering",
    "arriving": "entering", "arrives": "entering", "exiting": "exiting",
    "leaving": "exiting", "leaves": "exiting", "exits": "exiting",
    "parked": "parked", "parking": "parked", "idling": "parked",
    "unloading": "unloading", "loading": "unloading", "peering": "loitering",
    "photographing": "loitering", "looking": "loitering",
}

HAZARDS = {"smoke": "smoke", "fire": "fire", "flames": "fire", "flame": "fire",
           "water leak": "flood", "flooding": "flood", "sparks": "sparks"}

OBJECTS = {"unattended bag": "unattended_bag", "unattended package": "unattended_package",
           "abandoned bag": "unattended_bag", "backpack left": "unattended_bag"}

CLOTHING = re.compile(
    r"\b(?:in|wearing|with)\s+(?:a\s+)?((?:%s)\s+(?:jacket|hoodie|shirt|t-shirt|cap|helmet|vest|uniform|coat))"
    % "|".join(COLORS), re.I)

ZONE_ALIASES = {
    "main gate": "main_gate", "front gate": "main_gate", "gate": "main_gate",
    "garage": "garage", "driveway": "driveway", "parking lot": "parking_lot",
    "parking": "parking_lot", "office": "office", "warehouse": "warehouse",
    "loading dock": "loading_dock", "loading bay": "loading_dock",
    "back fence": "back_fence", "rear fence": "back_fence", "fence": "back_fence",
    "north perimeter": "north_perimeter", "perimeter": "north_perimeter",
    "dock": "dock",
}

QUIET = re.compile(r"\b(no activity|all clear|empty|nothing unusual|clear)\b", re.I)


def _find_zone(text: str, fallback: str) -> str:
    t = text.lower()
    for alias in sorted(ZONE_ALIASES, key=len, reverse=True):
        if re.search(r"\b" + re.escape(alias) + r"\b", t):
            return ZONE_ALIASES[alias]
    return fallback


def _find_action(clause: str) -> Optional[str]:
    t = clause.lower()
    for word, act in ACTIONS.items():
        if re.search(r"\b" + word + r"\b", t):
            return act
    return None


def _color_before(clause: str, pos: int) -> Optional[str]:
    window = clause[max(0, pos - 25):pos].lower()
    found = [c for c in COLORS if re.search(r"\b" + c + r"\b", window)]
    if not found:
        return None
    c = found[-1]
    return "grey" if c == "gray" else c


def _split_clauses(text: str) -> list[str]:
    # "blue truck at gate; two people walking to office, smoke near warehouse"
    parts = re.split(r";|\.\s|,\s(?:and\s)?|\band\b(?=\s+(?:a|an|one|two|three|\d))", text)
    return [p.strip() for p in parts if p and p.strip()]


def parse_description(text: str, default_zone: str = "unknown") -> list[Detection]:
    """Parse one frame caption into a list of detections."""
    detections: list[Detection] = []
    if not text or QUIET.search(text) and not re.search(
            r"person|man|woman|vehicle|truck|car|van|smoke|fire", text, re.I):
        return detections

    frame_zone = _find_zone(text, default_zone)

    for clause in _split_clauses(text):
        low = clause.lower()
        zone = _find_zone(clause, frame_zone)
        action = _find_action(clause)

        # --- hazards ---------------------------------------------------
        for word, htype in HAZARDS.items():
            if re.search(r"\b" + word + r"\b", low):
                detections.append(Detection(
                    category="hazard", label=htype.replace("_", " "), vtype=htype,
                    zone=zone, action=action, confidence=0.85))
                break

        # --- infrastructure: gate state -----------------------------------
        if re.search(r"gate (is |left |was )?(wide )?open", low):
            detections.append(Detection(category="infrastructure", label="gate open",
                                        vtype="gate_open", zone="main_gate"))

        # --- left-behind objects -------------------------------------------
        for word, otype in OBJECTS.items():
            if word in low:
                detections.append(Detection(category="object", label=word, vtype=otype,
                                            zone=zone, action=action))

        # --- vehicles ------------------------------------------------------
        vehicle = None
        for make, models in MAKES.items():
            m = re.search(r"\b" + make + r"\b", low)
            if not m:
                continue
            model, vtype = None, None
            for pattern, canon, vt in models:
                if re.search(pattern, low):
                    model, vtype = canon, vt
                    break
            if vtype is None:
                vtype = next((VEHICLE_WORDS[w] for w in VEHICLE_WORDS
                              if re.search(r"\b" + w + r"\b", low)), "car")
            color = _color_before(clause, m.start())
            vehicle = Detection(category="vehicle", label="", vtype=vtype, color=color,
                                make=make.title(), model=model, zone=zone, action=action)
            break
        if vehicle is None:
            for word in sorted(VEHICLE_WORDS, key=len, reverse=True):
                m = re.search(r"\b" + word + r"s?\b", low)
                if m:
                    vehicle = Detection(category="vehicle", label="", vtype=VEHICLE_WORDS[word],
                                        color=_color_before(clause, m.start()), zone=zone,
                                        action=action, confidence=0.8)
                    break
        if vehicle:
            bits = [vehicle.color, vehicle.make, vehicle.model,
                    vehicle.vtype if vehicle.vtype not in ("car",) or not vehicle.make else None]
            vehicle.label = " ".join(b for b in bits if b) or "vehicle"
            detections.append(vehicle)

        # --- people --------------------------------------------------------
        for word in sorted(PERSON_WORDS, key=len, reverse=True):
            m = re.search(r"\b" + word + r"\b", low)
            if not m:
                continue
            if re.search(r"\b(no|without|zero)\s+(other\s+)?$", low[:m.start()]):
                break  # "no people visible" is a negative observation
            count = PERSON_WORDS[word]
            if "group" in low:
                count = max(count, 3)
            num = re.search(r"\b(\d+|" + "|".join(NUMBER_WORDS) + r")\s+(?:\w+\s+)?" + word, low)
            if num:
                n = num.group(1)
                count = int(n) if n.isdigit() else NUMBER_WORDS[n]
            attrs = [a.lower() for a in CLOTHING.findall(clause)]
            if "guard" in low or "uniform" in low:
                attrs.append("security guard")
            label = ("person" if count == 1 else
                     "group of people" if "group" in low else f"{count} people")
            if attrs:
                label += " (" + ", ".join(attrs) + ")"
            # a person "entering" a vehicle zone is still a person event
            detections.append(Detection(category="person", label=label, vtype="person",
                                        count=count, attributes=attrs, zone=zone,
                                        action=action, confidence=0.88))
            break

    return detections


def perceive(frame: Frame) -> list[Detection]:
    return parse_description(frame.description, frame.telemetry.zone)
