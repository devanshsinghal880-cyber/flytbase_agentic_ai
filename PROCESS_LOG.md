# Process log: prompts and decisions

> FlytBase scores *how you directed the AI*. Keep this log honest and add your own steps. Screenshots of prompts and terminal output make good video material.

## 0. Before prompting
* Read the brief and noted the scoring: correctness 25%, reasoning/scalability 25%, innovation 30%, docs/process 20%. The code itself isn't reviewed; the deployed app, report and video are.
* Decision: simulate frames as text (allowed by the brief) and put the effort into **memory across frames + rules + index + Q&A**. Keep the `Detection` schema VLM-compatible so real video is a drop-in later.
* Picked the property: a logistics yard with 10 zones, so loitering, fence, loading-dock and after-hours scenarios all make sense.

## 1. First prompt (AI coding assistant)
> **[EDIT] paste your exact first prompt here.** Original message, in Hinglish: "help me build this project… as a project and hiring manager… make the best project", with the assignment PDF attached.

## 2. Build steps and what was directed
| Step | What the AI produced | My direction / review |
|---|---|---|
| Data model | `Telemetry`, `Frame`, `Detection`, `Track`, `Alert` dataclasses | Wanted `Track` to be the unit of memory (visits, dwell, zones) |
| Config | `config.yaml` with zones, night/business hours, whitelist/watchlist, rule thresholds | Owner-tunable without code changes |
| Perception | Caption parser (colour, make/model, type, action, zone, count, clothing, hazards) | Added negation ("no people visible") and the "animal isn't a person" case after reviewing output |
| Memory | Signature-based re-ID, visit counting, dwell timers | Defined a "visit" as exit followed by re-entry, or a long gap seen at the gate |
| Rules | 12 rules with cooldowns | Suppress generic "night person" when a specific high alert fires; ordinal wording ("2nd visit") |
| Index | SQLite + FTS5, tags and synonyms so "truck" finds pickups | |
| Analyst | LLM tool-use loop (5 read-only tools) + local fallback | Effort `low` for snappy answers; server-side fallbacks; never break the demo |
| Dashboard | Streamlit: overview map/timeline, replay, alerts, log, index search, chat, live-inject | |
| Tests | 31 behaviour tests | See bugs below |

## 3. Bugs found by tests, and fixes
1. `test_restricted_parking_after_dwell` failed: dwell timer reset after 10 min out of sight → vehicles keep dwell while in the same zone.
2. Dashboard review showed "Forklift stationary in restricted Warehouse for 180 min" → forklift whitelisted as site equipment + regression test.
3. F150 counted as 3 visits → an exit can never start a new visit.

## 4. Verification
* `pytest`: 31 passed.
* Streamlit `AppTest` headless run: all tabs render, chat answers, live inject and custom feed work with no exceptions.
* LLM analyst loop exercised against a mocked API (tool call, then tool result, then final answer). **[EDIT] After adding your key, test a few real questions and note the results here.**

## 5. What was new to me
**[EDIT]** e.g. SQLite FTS5, Streamlit, LLM tool use, Streamlit Cloud deployment.
