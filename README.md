# SkyWatch: Drone Security Analyst Agent

Prototype for the FlytBase Agentic AI assignment. A docked drone patrols a property. The agent processes telemetry and video frames, recognises objects and activity, remembers them across the day, raises security and safety alerts, indexes every frame, and answers follow-up questions.

```
telemetry + frame → perception → memory (tracks) → rules → alerts
                          └──────────── SQLite frame index (FTS5) ◄────┘
                                            ▲
                              analyst (Claude tool use / local) → dashboard
```

## Run locally
```bash
pip install -r requirements.txt
pytest                      # 31 behaviour tests
streamlit run app.py        # http://localhost:8501
```
Optional: `export ANTHROPIC_API_KEY=...` turns on the Claude analyst (tool use over the index) and the LLM summary. Without it, a local analyst answers.

## Deploy (free) on Streamlit Community Cloud
1. Push this folder to a GitHub repo.
2. Go to https://share.streamlit.io, choose **Create app**, pick the repo, branch `main`, main file `app.py`.
3. Optional: under **Advanced settings → Secrets**, add `ANTHROPIC_API_KEY = "sk-ant-..."`.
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
| `agent/analyst.py` | Follow-up Q&A (Claude tool use + local), one-line summary |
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
