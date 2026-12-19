# Drone Security Analyst Agent: Report

*Name · FlytBase engineering assignment · December 2026*
*Live demo: <deployed link> · Walkthrough video: <video link>*

> Draft. Lines marked **[EDIT]** need your own words. Evaluators want to see how *you* think, so rewrite anything that doesn't sound like you.

---

## 1. Feature spec

**Who it's for.** The owner or security manager of a fixed property (a yard, warehouse or campus) watched by one docked drone.

**Value.** A human guard cannot watch a live drone feed all day, and recorded video is useless unless someone knows what to look for. The agent watches every frame, remembers what it has seen during the day, and only interrupts a human when a rule says it matters. Each interruption comes with a recommended action. Afterwards the owner can ask plain questions ("did that blue pickup come back?") instead of scrubbing through hours of footage.

**Key requirements**

1. **Real-time, explainable alerts.** Security and safety events (loitering at night, fence climbing, smoke, low battery) must raise an alert within one frame of the evidence. Each alert states the time, zone, severity, the frame it came from and a recommended action. Repeats must be rate-limited so the guard isn't spammed.
2. **Day-long memory of objects.** The same vehicle or person must be recognised across frames, so the agent can say "blue Ford F150 entered twice today" and know a parked car has been there for 12 minutes.
3. **Searchable frame index.** Every frame is stored with its timestamp, telemetry and detected objects, and can be queried by time, object, zone or free text ("show all truck events").

## 2. Approach and design

See [ARCHITECTURE.md](ARCHITECTURE.md) for diagrams.

The pipeline is **perception, then memory, then rules, then index, then analyst**, called once per frame as it arrives:

* **Perception** turns a caption into structured detections: category, colour, make/model, normalised type, action, zone, count and clothing. It handles negation ("no people visible"), several objects in one frame, and animals that should not count as people.
* **Memory** links detections to *tracks*, the agent's memory of one real object over the day. It counts visits (exit followed by re-entry), measures dwell time per zone and writes context into the frame caption ("tracked for 3 min", "2nd visit today"). **This is what makes the agent reason across the whole video instead of frame by frame.**
* **Rules** are 12 small functions with parameters in `config.yaml`. Security: loitering, night person, perimeter breach, after-hours vehicle, repeat vehicle, watchlist, restricted-zone parking, gate open at night, unattended object. Safety: fire/smoke, low battery, high wind. Every rule has a cooldown. Whitelists cover the owner's car, the courier van in its delivery window and the forklift. Generic "night person" alerts are dropped when a more specific high-severity alert fires for the same frame.
* **Index**: SQLite tables for frames, detections and alerts, plus an FTS5 full-text index. Searching "truck" also finds pickups, through tags and synonyms.
* **Analyst**: a language-model agent with 5 read-only tools over the index. It picks the queries, then answers with evidence (times, frame ids, track ids). If there is no API key or a call fails, a local intent router answers the common questions, so the demo never breaks.

**[EDIT] Why I designed it this way:** e.g. "I split reasoning from perception on purpose. The brief lets us simulate frames as text, so I spent the time on memory and rules, which is where the agent actually reasons, and kept the detection schema identical to what a real detector + VLM would emit."

## 3. Assumptions

* Frames arrive as text captions (allowed by the brief). Telemetry includes position, altitude, battery, wind and which zone the camera is looking at.
* One property with 10 named zones. Night is 22:00 to 05:00 and business hours are 07:00 to 20:00 (both configurable).
* The simulated day is deterministic (seeded) and contains 95 frames: patrol frames every 20 minutes plus 32 scripted incident frames.
* People are re-identified by clothing when it's described. Otherwise the same zone within 10 minutes counts as the same person.

## 4. Tool choices

| Tool | Why |
|---|---|
| Python | Fastest path from logic to tests to UI |
| SQLite + FTS5 | Built into Python, real indexes, full-text search, no server needed for the demo |
| Streamlit + Plotly | A good-looking dashboard in pure Python, free to deploy |
| A hosted LLM via its Python SDK (optional) | Tool use for the follow-up-question agent and the one-line summary. A built-in analyst takes over with no key or on any error |
| pytest | Behaviour tests written as requirements |

**[EDIT] Things I considered:** e.g. "I considered running a real VLM (BLIP-2 / LLaVA) on a public drone video, but the brief allows simulated frames, and a VLM on CPU would make the deployed demo slow. With more time I'd plug one in at the perception layer (see Next steps)."

## 5. Testing

31 automated tests (`pytest`), all passing. They are written as behaviours:

| Area | Example tests |
|---|---|
| Perception | vehicle attributes parsed; "two people" gives count 2; "no people visible" gives no person; a fox is not a person |
| Logging | **truck logged correctly**: "Blue Ford F150 pickup parked at garage, 12:00."; same vehicle re-identified across frames; caption says "tracked for 2 min" |
| Alerts | **alert raised at midnight** for loitering (severity high); daytime loitering needs 3+ min of dwell; a guard in uniform raises no alert; fence climbing is critical; F150 "entered twice"; owner's Tesla raises no alert; smoke is safety-critical; battery 18% and wind 15 m/s alerts; cooldown gives 1 alert for 9 loitering frames |
| Index | query by object, by time window, full text; every frame indexed |
| Full day | all 11 expected incident types fire; quiet patrol frames raise no security alerts; follow-up answers are correct |
| Dynamic input | free-text feed format parsed (time, location, battery) and processed |

**Emergency and dynamic scenarios.** The dashboard has a *Test your own feed* tab. You can inject a live frame at any time, zone, battery level and wind speed and watch the agent react with the whole day as context (for example, a 3rd F150 entry at 23:55). You can also paste a new feed to replace the day.

**Bugs the tests caught** (good material for the report and video):
1. *Parked car never triggered "restricted parking".* The dwell timer was reset whenever the drone hadn't seen an object for 10 minutes. That's correct for people walking around, but wrong for a parked car the drone only passes every few minutes. Fix: vehicles keep their dwell timer while they stay in the same zone.
2. *That fix created a new false alarm.* The forklift was suddenly "parked in a restricted zone for 180 min". Fix: site equipment goes on the whitelist in config, and a regression test was added.
3. *The F150 counted as 3 visits instead of 2.* Being seen *leaving* after a long gap was counted as a new arrival. Fix: an exit can never start a visit.

**[EDIT]** Add anything you tried yourself on the deployed app.

## 6. Results

**One-line summary (generated):**
> Across 95 frames the drone tracked 8 people and 6 vehicles; the key incidents were a fence intrusion (02:30), smoke at the warehouse (13:15), night-time loitering at the main gate (00:02), and the blue Ford F150 pickup came in 2 times.

**Context-aware frame descriptions**
```
00:01 · Main gate · alt 40 m — person (dark hoodie) standing [P001, first sighting today].
00:04 · Main gate · alt 39 m — person (dark hoodie) loitering [P001, tracked for 3 min].
21:40 · Main gate · alt 39 m — blue Ford F150 pickup entering [V002, 2nd visit today].
```

**Alerts with recommendations** (12 for the simulated day)
```
[HIGH]     00:02 Person loitering at Main gate (~1 min) → hover with spotlight, audio warning, notify guard
[CRITICAL] 02:30 Possible intrusion: person climbing at Back fence → dispatch guard, keep drone overhead, call police if entry confirmed
[CRITICAL] 13:15 Smoke detected near Warehouse → call fire brigade, trigger alarm, hold drone upwind
[HIGH]     15:00 Drone battery at 18% → return to dock
[HIGH]     19:00 Watchlist vehicle: grey sedan at Loading dock → capture plate close-up
[MEDIUM]   19:12 Grey sedan stationary in restricted Loading dock for 12 min
[MEDIUM]   21:40 Blue Ford F150 pickup arrived after hours (2nd visit today)
[LOW]      21:40 Blue Ford F150 pickup entered twice today
[MEDIUM]   23:20 Main gate left open after hours
```

**Follow-up questions**
```
Q: What objects were in the video?
A: I tracked 17 unique objects: 8 people, 6 vehicles (black Tesla Model 3 sedan, blue Ford F150 pickup,
   forklift, grey sedan, silver Toyota Camry sedan, white van), 1 hazard and 1 other object.
Q: Show all truck events
A: 7 matching events: 08:10 entering @ main_gate … 21:42 parked @ garage (all track V002)
Q: What happened between 19:00 and 20:00?
A: grey sedan parked @ loading_dock at 19:00, 19:05, 19:12 (V005)
```

## 7. How I used AI tools

**[EDIT] Make this section yours: be specific and honest.** Suggested structure:

* **Before prompting:** what I worked out on paper (the 4 deliverables, the scoring weights, and deciding to put the effort into memory and rules rather than real video).
* **First prompt:** paste your actual first prompt.
* **What the AI built:** An AI coding assistant generated the first version of the perception parser, rule engine, SQLite schema, tests and Streamlit dashboard.
* **What I directed or changed:** e.g. the rule list and thresholds, the whitelist/watchlist idea, "night person" noise suppression, the visit-counting logic, the dashboard layout.
* **How I checked it:** I ran the tests and read the failures. The 3 bugs in section 5 were found this way, not by eyeballing output.
* **What was new to me:** e.g. SQLite FTS5, Streamlit, LLM tool use. Say how you learned it.

See `PROCESS_LOG.md` for the timeline of prompts and decisions.

## 8. Limitations and next steps

* **Real pixels:** add YOLOv8 + ByteTrack for boxes and tracking, and a VLM (Florence-2 / LLaVA) on keyframes for attributes like colour, make and clothing. Only the perception layer changes.
* **Re-identification:** CLIP embeddings per track instead of text signatures, so "the same blue pickup" survives different angles and lighting.
* **Plate recognition:** turns "blue F150" into an exact identity and a real whitelist.
* **Learned normal:** build a per-site baseline (usual cars, usual hours) and alert on anomalies instead of only on fixed rules.
* **Closed loop:** the agent could command the drone (orbit the intruder, return to dock) through FlytBase APIs, with a human approving.
* **Scale:** edge detection, a Kafka stream, per-site workers, Postgres/Timescale + a vector index (see ARCHITECTURE.md).
* **Evaluation:** a labelled set of incident frames with precision/recall per rule, to tune thresholds with data instead of guesses.
