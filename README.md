# SkyWatch: Drone Security Analyst Agent

Prototype for the FlytBase engineering assignment. A docked drone patrols a property. The agent processes telemetry and video frames, recognises objects and activity, remembers them across the day, raises security and safety alerts, indexes every frame, and answers follow-up questions.

```
telemetry + frame → perception → memory (tracks) → rules → alerts
                          └──────────── SQLite frame index (FTS5) ◄────┘
                                            ▲
                              analyst (LLM tool use / built-in) → dashboard
```

## Run locally
```bash
pip install -r requirements.txt
pytest                      # 31 behaviour tests
streamlit run app.py        # http://localhost:8501
```
Optional: set `LLM_API_KEY` and `LLM_MODEL` to turn on the language-model analyst (tool use over the index) and the generated summary. Without them, the built-in analyst answers.

## Deploy (free) on Streamlit Community Cloud
1. Push this folder to a GitHub repo.
2. Go to https://share.streamlit.io, choose **Create app**, pick the repo, branch `main`, main file `app.py`.
3. Optional: under **Advanced settings → Secrets**, add `LLM_API_KEY = "..."` and `LLM_MODEL = "..."`.
4. Deploy. Under **Share**, make the app public so reviewers can open it.

Alternative: the `Dockerfile` runs on Hugging Face Spaces (Docker SDK, port 7860), Render or Railway.

## Layout
| Path | What |
|---|---|
| `agent/models.py` | Telemetry, Frame, Detection, Track, Alert |
| `agent/perception.py` | Caption → structured detections |
| `agent/memory.py` | Re-identification, visits, dwell |
| `agent/rules.py`, `agent/config.yaml` | 12 security/safety rules, all thresholds in YAML |
| `agent/index.py` | SQLite frames/detections/alerts + FTS5 |
| `agent/analyst.py` | Follow-up Q&A (LLM tool use + built-in), one-line summary |
| `agent/simulator.py` | Simulated day + plain-text feed parser |
| `app.py` | Streamlit dashboard |
| `tests/` | pytest behaviour tests |
| `docs/` | Report draft, architecture, process log, demo script |

## Text feed format
```
Frame 1: Time 00:01, location: main gate | Person in black hoodie standing at main gate
Frame 2: 00:05, blue truck at gate
Frame 3: Time 15:00, location: back fence, battery 18% | All clear
```
