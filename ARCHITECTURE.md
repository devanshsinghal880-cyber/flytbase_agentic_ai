# Architecture

## Prototype (what is built and running)

```mermaid
flowchart LR
    subgraph Drone["Docked drone (simulated)"]
        T[Telemetry<br/>time, x/y, altitude,<br/>battery, wind, zone]
        V[Video frame<br/>text caption]
    end

    T --> P
    V --> P[Perception<br/>caption → structured detections<br/>type, colour, make/model,<br/>action, zone, count]
    P --> M[Memory / Tracker<br/>re-identifies objects across frames<br/>visits, dwell time, zones]
    M --> R[Rule engine<br/>12 security + safety rules<br/>config.yaml, cooldowns]
    M --> C[Context-aware caption<br/>'blue F150 entering · 2nd visit today']
    R --> A[Alerts<br/>severity + recommendation]
    C --> I[(SQLite frame index<br/>frames · detections · alerts<br/>+ FTS5 full-text)]
    A --> I
    P --> I
    I --> Q[Analyst<br/>LLM tool-use agent<br/>or built-in intent router]
    I --> D[Streamlit dashboard<br/>map, timeline, replay,<br/>alerts, index search, chat]
    Q --> D
```

**One frame's journey** (`SecurityAgent.process`):

1. Perception parses the caption, for example "Blue Ford F150 pickup entering through main gate", into a `Detection`: vehicle, blue, Ford, F150, pickup, entering, main_gate.
2. Memory matches it to an existing `Track` by signature (`blue|ford|f150|pickup`). If the vehicle had exited earlier and is now entering again, `visits` goes up by one.
3. The rule engine sees the detection, its track and the telemetry. For example, `after_hours_vehicle` fires when this is a new visit outside 07:00 to 20:00 and the vehicle is not on the whitelist.
4. A context-aware caption is written: `21:40 · Main gate · alt 39 m — blue Ford F150 pickup entering [V002, 2nd visit today].`
5. The frame, its detections (with track id and search tags) and any alerts are written to SQLite.

Telemetry-only rules (low battery, high wind) run on every frame, even when the frame has no detections.

## Why these choices

| Decision | Choice | Why |
|---|---|---|
| Perception input | Text captions (allowed by the brief) | Lets the reasoning layer be built and tested deterministically. The `Detection` schema matches what a detector + VLM would output, so swapping in real video only touches the perception layer. |
| Identity | Signature match (colour + make + model + type; clothing for people) plus a time/zone window for generic descriptions | This is what answers "did the same truck come back?". Embedding-based re-ID would replace it on real pixels. |
| Rules | Python functions with parameters in YAML | Easy for an owner to tune (zones, thresholds, whitelist/watchlist) and easy to test one by one. Cooldowns stop alert spam. |
| Index | SQLite + FTS5 | Zero setup, indexed by time, category and track. FTS5 covers free-text queries. The schema maps directly to Postgres/Timescale. |
| Q&A | An LLM with 5 read-only tools over the index, plus a local fallback | The LLM decides which queries to run and only answers from tool results, so it cannot invent events. The fallback keeps the demo working with no key or no network. |
| UI | Streamlit | Python end to end and free hosting, which suits a 2-day build. |

## Scaling to a real fleet

```mermaid
flowchart LR
    D1[Dock 1..N<br/>RTSP video + MAVLink telemetry] --> E[Edge box at dock<br/>YOLO detector + tracker<br/>keyframe sampling 1-2 fps]
    E -->|events + keyframes| K[(Kafka / MQTT<br/>per-site topics)]
    K --> W[Stream workers<br/>memory + rules per site<br/>stateless, keyed by site_id]
    W --> AL[Alert service<br/>push / SMS / guard app]
    W --> DB[(Postgres + Timescale<br/>frames, detections, tracks)]
    E -->|keyframes| S3[(Object storage<br/>S3 / GCS)]
    S3 --> VLM[VLM captioner + CLIP embeddings<br/>only on 'interesting' frames]
    VLM --> VS[(Vector index<br/>pgvector / Qdrant)]
    DB --> API[Query API + LLM analyst]
    VS --> API
    API --> UI[Operator dashboard]
```

Key ideas:

* **Run cheap models first.** A small detector runs on every frame at the edge. The expensive VLM and LLM only run on frames where something changed (new track, rule near threshold). That cuts the expensive calls by orders of magnitude.
* **Partition by site.** Memory and rules are per property, so workers scale horizontally by `site_id` with no shared state.
* **Two indexes.** Structured SQL for "by time / by object / by zone", plus vector search over CLIP embeddings for "find frames that look like this" and for re-identification.
* **Latency budget.** Alerts are raised in the stream worker (well under a second after the detection). Summaries and Q&A are off the hot path.
* **Day memory to long-term memory.** Tracks roll up into a per-site "known entities" table (staff cars, courier van), which turns into an auto-learned whitelist.
