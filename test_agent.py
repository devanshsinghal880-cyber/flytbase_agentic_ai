"""Behaviour tests for the Drone Security Analyst Agent.

Each test reads like a requirement: "truck logged correctly", "alert raised
at midnight", "no false alarm for the owner's car", and so on.
"""
from datetime import datetime

import pytest

from agent.analyst import LocalAnalyst, local_summary
from agent.models import Frame, Telemetry
from agent.perception import parse_description
from agent.pipeline import SecurityAgent
from agent.simulator import generate_day, parse_text_feed


def frame(fid, hhmm, desc, zone="main_gate", **tel):
    h, m = map(int, hhmm.split(":"))
    ts = datetime(2026, 12, 18, h, m)
    t = Telemetry(ts=ts, zone=zone, x=0, y=0, altitude_m=40,
                  battery_pct=tel.get("battery_pct", 90), wind_mps=tel.get("wind_mps", 3))
    return Frame(frame_id=fid, ts=ts, description=desc, telemetry=t)


def run(*frames):
    agent = SecurityAgent()
    agent.run(list(frames))
    return agent


def rules_fired(agent):
    return [a.rule for a in agent.alerts]


@pytest.fixture(scope="module")
def day_agent():
    agent = SecurityAgent()
    agent.run(generate_day())
    return agent


# ------------------------------------------------------------- perception
class TestPerception:
    def test_vehicle_attributes(self):
        (d,) = parse_description("Blue Ford F150 pickup entering through main gate")
        assert (d.category, d.color, d.make, d.model, d.vtype, d.action, d.zone) == \
            ("vehicle", "blue", "Ford", "F150", "pickup", "entering", "main_gate")

    def test_generic_truck(self):
        (d,) = parse_description("Frame 1: blue truck at gate")
        assert d.vtype == "truck" and d.color == "blue" and d.zone == "main_gate"

    def test_people_count_and_clothing(self):
        (d,) = parse_description("Two people walking to office entrance")
        assert d.count == 2 and d.zone == "office"
        (p,) = parse_description("Person in dark hoodie loitering at main gate")
        assert "dark hoodie" in p.attributes and p.action == "loitering"

    def test_multiple_objects_in_one_frame(self):
        dets = parse_description("Blue Ford F150 parked at garage; man in red jacket carrying boxes")
        assert {d.category for d in dets} == {"vehicle", "person"}

    def test_negation_and_quiet_frames(self):
        assert parse_description("No activity at back fence") == []
        dets = parse_description("Main gate left open, no people visible")
        assert [d.vtype for d in dets] == ["gate_open"]

    def test_animal_is_not_a_person(self):
        assert parse_description("Fox crossing north perimeter, no other movement") == []


# ------------------------------------------------------------- logging
class TestLogging:
    def test_truck_logged_correctly(self):
        agent = run(frame(1, "12:00", "Blue Ford F150 parked at garage", zone="garage"))
        assert agent.logs[0].text == "Blue Ford F150 pickup parked at garage, 12:00."
        row = agent.index.query_detections(obj="truck")[0]
        assert row["make"] == "Ford" and row["zone"] == "garage"

    def test_same_vehicle_reidentified_across_frames(self):
        agent = run(frame(1, "08:10", "Blue Ford F150 pickup entering through main gate"),
                    frame(2, "12:00", "Blue Ford F150 parked at garage", zone="garage"))
        assert len(agent.memory.by_category("vehicle")) == 1
        assert agent.memory.by_category("vehicle")[0].visits == 1  # still same visit

    def test_context_aware_caption(self):
        agent = run(frame(1, "00:01", "Person in dark hoodie standing at main gate"),
                    frame(2, "00:03", "Person in dark hoodie loitering at main gate"))
        assert "tracked for 2 min" in agent.results[-1].caption


# ------------------------------------------------------------- alerts
class TestAlerts:
    def test_alert_raised_at_midnight_for_loitering(self):
        agent = run(frame(1, "00:01", "Person standing at main gate"),
                    frame(2, "00:02", "Person loitering at main gate"))
        loiter = [a for a in agent.alerts if a.rule == "loitering"]
        assert loiter and loiter[0].severity == "high"
        assert "Person loitering at Main gate, 00:02" in loiter[0].message

    def test_daytime_loitering_needs_dwell_time(self):
        agent = run(frame(1, "11:00", "Person standing at main gate"))
        assert "loitering" not in rules_fired(agent)
        agent = run(frame(1, "11:00", "Person standing at main gate"),
                    frame(2, "11:04", "Person standing at main gate"))
        assert "loitering" in rules_fired(agent)

    def test_guard_is_not_an_intruder(self):
        agent = run(frame(1, "02:00", "Security guard in navy uniform walking at warehouse",
                          zone="warehouse"))
        assert agent.alerts == []

    def test_perimeter_breach_is_critical(self):
        agent = run(frame(1, "02:30", "Person climbing back fence", zone="back_fence"))
        assert agent.alerts[0].rule == "perimeter_breach"
        assert agent.alerts[0].severity == "critical"
        assert "night_person" not in rules_fired(agent)  # no duplicate noise

    def test_repeat_vehicle_entered_twice(self):
        agent = run(frame(1, "08:10", "Blue Ford F150 pickup entering through main gate"),
                    frame(2, "17:30", "Blue Ford F150 pickup exiting via main gate"),
                    frame(3, "21:40", "Blue Ford F150 pickup entering through main gate"))
        msgs = [a.message for a in agent.alerts if a.rule == "repeat_vehicle"]
        assert msgs == ["Blue Ford F150 pickup entered twice today (latest 21:40)."]
        assert "after_hours_vehicle" in rules_fired(agent)

    def test_whitelisted_owner_car_no_alert(self):
        agent = run(frame(1, "21:30", "Black Tesla Model 3 entering through main gate"))
        assert agent.alerts == []

    def test_fire_is_safety_critical(self):
        agent = run(frame(1, "13:15", "Thin smoke rising near warehouse roof", zone="warehouse"))
        a = agent.alerts[0]
        assert (a.rule, a.kind, a.severity) == ("fire_smoke", "safety", "critical")

    def test_low_battery_and_high_wind_from_telemetry(self):
        agent = run(frame(1, "15:00", "All clear", battery_pct=18),
                    frame(2, "16:00", "All clear", wind_mps=15))
        assert rules_fired(agent) == ["low_battery", "high_wind"]

    def test_cooldown_prevents_alert_spam(self):
        frames = [frame(i, f"00:{i:02d}", "Person in dark hoodie loitering at main gate")
                  for i in range(1, 10)]
        agent = run(*frames)
        assert rules_fired(agent).count("loitering") == 1

    def test_restricted_parking_after_dwell(self):
        agent = run(frame(1, "19:00", "Grey sedan parked at loading dock", zone="loading_dock"),
                    frame(2, "19:12", "Grey sedan parked at loading dock", zone="loading_dock"))
        assert "restricted_parking" in rules_fired(agent)
        assert "watchlist_match" in rules_fired(agent)


# ------------------------------------------------------------- index
class TestIndex:
    def test_query_by_object(self, day_agent):
        rows = day_agent.index.query_detections(obj="truck")
        assert rows and all("F150" in r["label"] for r in rows)

    def test_query_by_time(self, day_agent):
        rows = day_agent.index.query_frames(start=datetime(2026, 12, 18, 0, 0),
                                            end=datetime(2026, 12, 18, 0, 10))
        assert [r["frame_id"] for r in rows] == [1, 2, 3, 4, 5, 6]

    def test_full_text_search(self, day_agent):
        rows = day_agent.index.query_frames(text="smoke")
        assert {r["ts"][11:16] for r in rows} == {"13:15", "13:16"}

    def test_every_frame_indexed(self, day_agent):
        assert day_agent.index.frame_count() == len(day_agent.results)


# ------------------------------------------------------------- full day + Q&A
class TestDayScenario:
    def test_expected_incidents_detected(self, day_agent):
        fired = set(rules_fired(day_agent))
        assert {"loitering", "perimeter_breach", "fire_smoke", "low_battery", "high_wind",
                "repeat_vehicle", "after_hours_vehicle", "watchlist_match",
                "restricted_parking", "gate_open_night", "unattended_object"} <= fired

    def test_no_alerts_on_quiet_patrol_frames(self, day_agent):
        quiet = [r for r in day_agent.results if r.frame.description.startswith("No activity")]
        assert all(not r.alerts or all(a.kind == "safety" for a in r.alerts) for r in quiet)

    def test_followup_what_objects(self, day_agent):
        ans = LocalAnalyst(day_agent).answer("What objects were in the video?")
        assert "blue Ford F150 pickup" in ans.text and "people" in ans.text

    def test_followup_visit_count(self, day_agent):
        ans = LocalAnalyst(day_agent).answer("How many times did the blue F150 enter?")
        assert "2 visit(s)" in ans.text

    def test_followup_time_window(self, day_agent):
        ans = LocalAnalyst(day_agent).answer("What happened between 19:00 and 20:00?")
        assert "grey sedan" in ans.text

    def test_summary_is_one_sentence(self, day_agent):
        s = local_summary(day_agent)
        assert s.count(". ") == 0 and "fence intrusion" in s


def test_text_feed_format():
    frames = parse_text_feed("Frame 1: Time 00:01, location: gate | person loitering\n"
                             "Frame 2: 00:05, blue truck at gate\n"
                             "Frame 3: Time 15:00, location: back fence, battery 18% | All clear")
    assert [f.telemetry.zone for f in frames] == ["main_gate", "main_gate", "back_fence"]
    assert frames[1].description == "blue truck at gate"
    assert frames[2].telemetry.battery_pct == 18
    agent = run(*frames)
    assert "low_battery" in rules_fired(agent)


def test_site_equipment_is_not_a_parking_violation(day_agent):
    # Regression: a forklift seen in the warehouse all day was flagged as
    # "stationary in restricted zone for 180 min" once parked-vehicle dwell was fixed.
    assert not any("Forklift" in a.message for a in day_agent.alerts)
