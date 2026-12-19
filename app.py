"""Streamlit dashboard for the Drone Security Analyst Agent.

Run locally:  streamlit run app.py
"""
from __future__ import annotations

import os
import time as _time
from datetime import datetime, time

import pandas as pd
import plotly.graph_objects as go
import streamlit as st

from agent.analyst import LLMAnalyst, LocalAnalyst, local_summary
from agent.models import SEVERITY_ORDER
from agent.pipeline import SecurityAgent
from agent.simulator import generate_day, parse_text_feed, to_text_feed

st.set_page_config(page_title="SkyWatch · Drone Security Analyst", page_icon="🛰️",
                   layout="wide")

SEV_COLOR = {"critical": "#ff4d4f", "high": "#ff8c1a", "medium": "#f5c518",
             "low": "#4da3ff", "info": "#8c8c8c"}

st.markdown("""
<style>
.block-container {padding-top: 1.4rem;}
.summary {background: linear-gradient(90deg,#0f2a44,#132f2a); border:1px solid #1f4e79;
  border-radius:12px; padding:14px 18px; font-size:1.05rem; margin-bottom:10px;}
.card {border-radius:10px; padding:10px 14px; margin-bottom:8px; background:#141a22;
  border-left:6px solid var(--c);}
.card .t {font-size:.8rem; opacity:.7}
.card .m {font-weight:600; margin:2px 0}
.card .r {font-size:.88rem; opacity:.9}
.caption {font-family: ui-monospace, Menlo, monospace; background:#10161d; border-radius:8px;
  padding:10px 12px; border:1px solid #233142;}
.pill {display:inline-block; padding:2px 10px; border-radius:20px; font-size:.75rem;
  background:#1d2a38; margin-right:6px}
</style>""", unsafe_allow_html=True)


# ------------------------------------------------------------------ state
def _secret(name: str) -> str | None:
    val = os.environ.get(name)
    if not val:
        try:
            val = st.secrets.get(name)
        except Exception:
            val = None
    return val or None


def api_key() -> str | None:
    return st.session_state.get("user_key") or _secret("LLM_API_KEY")


def model_id() -> str | None:
    return st.session_state.get("user_model") or _secret("LLM_MODEL")


def build(frames) -> None:
    agent = SecurityAgent()
    agent.run(frames)
    st.session_state.agent = agent
    st.session_state.frames = frames
    st.session_state.chat = []
    st.session_state.summary = None
    st.session_state.analyst = None


if "agent" not in st.session_state:
    build(generate_day())

agent: SecurityAgent = st.session_state.agent


def analyst():
    if st.session_state.get("analyst") is None:
        key = api_key()
        m = model_id()
        st.session_state.analyst = (LLMAnalyst(agent, key, m) if key and m
                                    else LocalAnalyst(agent))
    return st.session_state.analyst


def summary() -> str:
    if not st.session_state.get("summary"):
        a = analyst()
        st.session_state.summary = a.summary() if isinstance(a, LLMAnalyst) \
            else local_summary(agent)
    return st.session_state.summary


cfg = agent.config["property"]
zones = cfg["zones"]

# ---------------------------------------------------------------- sidebar
with st.sidebar:
    st.markdown("## 🛰️ SkyWatch")
    st.caption("Drone Security Analyst Agent · prototype")
    st.markdown(f"**Site:** {cfg['name']}  \n**Day:** {agent.results[0].frame.ts:%d %b %Y}"
                if agent.results else "")
    is_llm = isinstance(analyst(), LLMAnalyst)
    st.markdown("**Analyst mode:** " + ("🟢 Language model + index tools" if is_llm
                                        else "🟢 Built-in analyst (rules + index)"))
    with st.expander("Connect a language model (optional)"):
        k = st.text_input("API key (kept only in this browser session)", type="password")
        mdl = st.text_input("Model id")
        if st.button("Connect") and k and mdl:
            st.session_state.user_key = k
            st.session_state.user_model = mdl
            st.session_state.analyst = None
            st.session_state.summary = None
            st.rerun()
    st.divider()
    st.markdown("**Data source**")
    if st.button("↺ Reload simulated full day", width="stretch"):
        build(generate_day())
        st.rerun()
    st.download_button("⬇ Download today's feed (text)", to_text_feed(st.session_state.frames),
                       file_name="drone_feed.txt", width="stretch")
    st.divider()
    st.caption("Pipeline: telemetry + frames → perception → memory (tracks) → rules → "
               "alerts, all written to a SQLite frame index (FTS5).")

# ----------------------------------------------------------------- header
st.markdown("# Drone Security Analyst Agent")
st.markdown(f"<div class='summary'>📋 <b>Shift summary:</b> {summary()}</div>",
            unsafe_allow_html=True)

s = agent.stats()
c = st.columns(6)
c[0].metric("Frames indexed", s["frames"])
c[1].metric("Detections", s["detections"])
c[2].metric("Unique people", s["unique_people"])
c[3].metric("Unique vehicles", s["unique_vehicles"])
c[4].metric("Alerts", s["alerts"])
c[5].metric("Critical / high", f"{s['critical']} / {s['high']}")

tabs = st.tabs(["🗺️ Overview", "▶️ Live replay", "🚨 Alerts", "📜 Event log",
                "🔎 Frame index", "💬 Ask the agent", "🧪 Test your own feed"])


def alert_card(a: dict) -> str:
    col = SEV_COLOR[a["severity"]]
    return (f"<div class='card' style='--c:{col}'><div class='t'>{a['ts'][11:16]} · "
            f"{a['severity'].upper()} · {a['kind']} · {a['rule']} · frame {a['frame_id']}</div>"
            f"<div class='m'>{a['message']}</div><div class='r'>➜ {a['recommendation']}</div>"
            f"</div>")


def hhmm(ts: datetime) -> float:
    return ts.hour + ts.minute / 60


# --------------------------------------------------------------- overview
with tabs[0]:
    left, right = st.columns([1.15, 1])
    with left:
        st.subheader("Property map")
        fig = go.Figure()
        xs = [r.frame.telemetry.x for r in agent.results]
        ys = [r.frame.telemetry.y for r in agent.results]
        fig.add_trace(go.Scatter(x=xs, y=ys, mode="lines", line=dict(color="#2b5d8a", width=1),
                                 name="drone path", hoverinfo="skip"))
        fig.add_trace(go.Scatter(
            x=[z["x"] for z in zones.values()], y=[z["y"] for z in zones.values()],
            mode="markers+text", text=[z["label"] for z in zones.values()],
            textposition="top center",
            marker=dict(size=[22 if z.get("restricted") else 16 for z in zones.values()],
                        color=["#7a3b3b" if z.get("restricted") else "#2f5d3a"
                               for z in zones.values()], symbol="square"),
            name="zones (red = restricted)"))
        for sev in ("critical", "high", "medium", "low"):
            al = [a for a in agent.alerts if a.severity == sev]
            if al:
                fig.add_trace(go.Scatter(
                    x=[zones.get(a.zone, {"x": 0})["x"] + 3 for a in al],
                    y=[zones.get(a.zone, {"y": 0})["y"] - 3 for a in al],
                    mode="markers", marker=dict(size=13, color=SEV_COLOR[sev],
                                                line=dict(width=1, color="white")),
                    text=[f"{a.ts:%H:%M} {a.message}" for a in al], hoverinfo="text",
                    name=f"{sev} alerts"))
        fig.update_layout(height=470, margin=dict(l=0, r=0, t=10, b=0),
                          xaxis=dict(visible=False), yaxis=dict(visible=False,
                                                                scaleanchor="x"),
                          legend=dict(orientation="h", y=-0.05),
                          plot_bgcolor="#0e1117", paper_bgcolor="#0e1117")
        st.plotly_chart(fig, width="stretch")
    with right:
        st.subheader("24-hour activity timeline")
        det_rows = agent.index.query_detections(limit=5000)
        tl = go.Figure()
        cats = ["person", "vehicle", "hazard", "object", "infrastructure"]
        for i, cat in enumerate(cats):
            pts = [r for r in det_rows if r["category"] == cat]
            tl.add_trace(go.Scatter(
                x=[hhmm(datetime.fromisoformat(r["ts"])) for r in pts], y=[cat] * len(pts),
                mode="markers", marker=dict(size=9, opacity=.8),
                text=[f"{r['ts'][11:16]} {r['label']} {r['action'] or ''}" for r in pts],
                hoverinfo="text", name=cat))
        for a in agent.alerts:
            tl.add_vline(x=hhmm(a.ts), line=dict(color=SEV_COLOR[a.severity], width=1,
                                                 dash="dot"))
        tl.add_vrect(x0=22, x1=24, fillcolor="#223", opacity=.35, line_width=0)
        tl.add_vrect(x0=0, x1=5, fillcolor="#223", opacity=.35, line_width=0)
        tl.update_layout(height=260, margin=dict(l=0, r=0, t=10, b=0), showlegend=False,
                         xaxis=dict(range=[0, 24], dtick=2, title="hour (shaded = night)"),
                         plot_bgcolor="#0e1117", paper_bgcolor="#0e1117")
        st.plotly_chart(tl, width="stretch")
        st.subheader("Most serious alerts")
        top = sorted(agent.index.alerts(), key=lambda a: (-SEVERITY_ORDER[a["severity"]],
                                                          a["ts"]))[:4]
        st.markdown("".join(alert_card(a) for a in top), unsafe_allow_html=True)

    st.subheader("Objects the agent remembers (tracked across frames)")
    tracks = LocalAnalyst(agent).tools.list_tracks()
    st.dataframe(pd.DataFrame(tracks), width="stretch", hide_index=True)

# ----------------------------------------------------------- live replay
with tabs[1]:
    st.caption("Step through the feed as the agent saw it. Each frame shows the raw input, "
               "the telemetry, what perception extracted and the agent's context-aware caption.")
    n = len(agent.results)
    cc = st.columns([4, 1])
    idx = cc[0].slider("Frame", 1, n, st.session_state.get("replay_idx", 1), key="replay")
    play = cc[1].button("▶ Play next 15", width="stretch")
    holder = st.empty()

    def show(i: int):
        r = agent.results[i - 1]
        t = r.frame.telemetry
        with holder.container():
            a, b = st.columns([1.4, 1])
            with a:
                st.markdown(f"**Frame {r.frame.frame_id}** · {r.frame.ts:%H:%M} · "
                            f"<span class='pill'>{zones.get(t.zone, {}).get('label', t.zone)}"
                            f"</span>", unsafe_allow_html=True)
                st.markdown(f"Raw input: _“{r.frame.description}”_")
                st.markdown(f"<div class='caption'>{r.caption}</div>", unsafe_allow_html=True)
                if r.detections:
                    st.dataframe(pd.DataFrame([{k: d.to_dict()[k] for k in
                                               ("category", "label", "action", "zone",
                                                "track_id", "confidence")}
                                              for d in r.detections]),
                                 hide_index=True, width="stretch")
                if r.alerts:
                    st.markdown("".join(alert_card(al.to_dict() | {"ts": al.ts.isoformat()})
                                        for al in r.alerts), unsafe_allow_html=True)
            with b:
                m = st.columns(2)
                m[0].metric("Altitude", f"{t.altitude_m:.0f} m")
                m[1].metric("Battery", f"{t.battery_pct:.0f}%")
                m = st.columns(2)
                m[0].metric("Wind", f"{t.wind_mps:.0f} m/s")
                m[1].metric("Position", f"{t.x:.0f}, {t.y:.0f}")
                st.markdown("**Log lines**")
                for l in r.logs:
                    st.markdown(f"- {l.text}")

    if play:
        for i in range(idx, min(n, idx + 15) + 1):
            show(i)
            _time.sleep(0.6)
        st.session_state.replay_idx = min(n, idx + 15)
    else:
        show(idx)

# ---------------------------------------------------------------- alerts
with tabs[2]:
    f1, f2 = st.columns(2)
    kind = f1.multiselect("Type", ["security", "safety"], default=["security", "safety"])
    sev = f2.select_slider("Minimum severity", ["info", "low", "medium", "high", "critical"],
                           value="low")
    rows = [a for a in agent.index.alerts() if a["kind"] in kind
            and SEVERITY_ORDER[a["severity"]] >= SEVERITY_ORDER[sev]]
    st.caption(f"{len(rows)} alert(s)")
    st.markdown("".join(alert_card(a) for a in rows), unsafe_allow_html=True)

# ------------------------------------------------------------- event log
with tabs[3]:
    cats = st.multiselect("Category", ["person", "vehicle", "hazard", "object",
                                       "infrastructure"],
                          default=["person", "vehicle", "hazard", "object", "infrastructure"])
    log = pd.DataFrame([{"time": l.ts[11:16], "event": l.text, "category": l.category,
                         "zone": l.zone, "track": l.track_id, "frame": l.frame_id}
                        for l in agent.logs if l.category in cats])
    st.dataframe(log, width="stretch", hide_index=True, height=520)

# ----------------------------------------------------------- frame index
with tabs[4]:
    st.caption("Every frame is stored in SQLite with timestamp, telemetry, detections and "
               "track ids, plus a full-text (FTS5) index over descriptions.")
    q1, q2, q3 = st.columns([1.2, 1, 1])
    presets = {"—": {}, "Show all truck events": {"obj": "truck"},
               "People at night (22:00–05:00)": {"obj": "person", "night": True},
               "Everything at the main gate": {"zone": "main_gate"},
               "Smoke / fire": {"obj": "smoke"}}
    preset = q1.selectbox("Quick query", list(presets))
    p = presets[preset]
    obj = q1.text_input("Object (e.g. truck, person, blue F150, van)", p.get("obj", ""))
    zone_opts = ["(any)"] + list(zones)
    zone = q2.selectbox("Zone", zone_opts,
                        index=zone_opts.index(p["zone"]) if "zone" in p else 0)
    text = q2.text_input("Free-text search in frames (FTS5)", "")
    tr = q3.slider("Time window", value=(time(0, 0), time(23, 59)), format="HH:mm")
    day = agent.results[0].frame.ts.date()
    start, end = datetime.combine(day, tr[0]), datetime.combine(day, tr[1])
    z = None if zone == "(any)" else zone
    if text:
        res = agent.index.query_frames(text=text, start=start, end=end, zone=z)
        df = pd.DataFrame([{"time": r["ts"][11:16], "frame": r["frame_id"], "zone": r["zone"],
                            "caption": r["caption"]} for r in res])
    else:
        res = agent.index.query_detections(obj=obj or None, zone=z, start=start, end=end)
        if p.get("night"):
            res = [r for r in res if r["ts"][11:16] >= "22:00" or r["ts"][11:16] < "05:00"]
        df = pd.DataFrame([{"time": r["ts"][11:16], "frame": r["frame_id"],
                            "object": r["label"], "action": r["action"], "zone": r["zone"],
                            "track": r["track_id"]} for r in res])
    st.markdown(f"**{len(df)} result(s)**")
    st.dataframe(df, width="stretch", hide_index=True, height=420)
    with st.expander("All frames (raw index)"):
        st.dataframe(pd.DataFrame(agent.index.query_frames(limit=5000)),
                     width="stretch", hide_index=True)

# ------------------------------------------------------------------ chat
with tabs[5]:
    st.caption("Ask follow-up questions. The agent answers from its memory and the frame "
               "index; with a language model connected it picks which index tools to call.")
    ex = ["What objects were in the video?", "How many times did the blue F150 enter?",
          "Show all truck events", "What happened between 19:00 and 20:00?",
          "Any safety alerts?", "What should I do first?"]
    ecols = st.columns(len(ex))
    clicked = None
    for i, e in enumerate(ex):
        if ecols[i].button(e, width="stretch", key=f"ex{i}"):
            clicked = e
    for m in st.session_state.chat:
        with st.chat_message(m["role"]):
            st.markdown(m["content"])
            if m.get("meta"):
                st.caption(m["meta"])
    q = st.chat_input("Ask the agent…") or clicked
    if q:
        st.session_state.chat.append({"role": "user", "content": q})
        with st.chat_message("user"):
            st.markdown(q)
        with st.chat_message("assistant"):
            with st.spinner("Thinking over the frame index…"):
                ans = analyst().answer(q)
            st.markdown(ans.text)
            meta = f"answered by: {ans.source}"
            if ans.tool_calls:
                meta += " · tools: " + " → ".join(ans.tool_calls)
            st.caption(meta)
        st.session_state.chat.append({"role": "assistant", "content": ans.text, "meta": meta})

# ------------------------------------------------------- custom feed
with tabs[6]:
    st.caption("Dynamic input: paste your own feed, or inject one live frame into today's "
               "run and watch the agent react with full context of the day so far.")
    a, b = st.columns(2)
    with a:
        st.markdown("**Inject a live frame**")
        last = agent.results[-1].frame.ts
        t_in = st.time_input("Time", value=time(23, 55), step=60)
        zone_in = st.selectbox("Camera zone", list(zones), index=list(zones).index("main_gate"))
        desc_in = st.text_input("What the camera sees",
                                "Blue Ford F150 pickup entering through main gate")
        bat = st.slider("Battery %", 5, 100, 80)
        wind = st.slider("Wind m/s", 0, 25, 4)
        if st.button("Process frame", type="primary"):
            from agent.models import Frame, Telemetry
            ts = datetime.combine(last.date(), t_in)
            zz = zones[zone_in]
            fr = Frame(frame_id=max(r.frame.frame_id for r in agent.results) + 1, ts=ts,
                       description=desc_in,
                       telemetry=Telemetry(ts=ts, zone=zone_in, x=zz["x"], y=zz["y"],
                                           altitude_m=40, battery_pct=bat, wind_mps=wind))
            res = agent.process(fr)
            st.session_state.summary = None
            st.markdown(f"<div class='caption'>{res.caption}</div>", unsafe_allow_html=True)
            for l in res.logs:
                st.markdown(f"- {l.text}")
            if res.alerts:
                st.markdown("".join(alert_card(al.to_dict()) for al in res.alerts),
                            unsafe_allow_html=True)
            else:
                st.success("No alert: nothing in the rules needs a human for this frame.")
    with b:
        st.markdown("**Replace the day with your own feed**")
        sample = ("Frame 1: Time 00:01, location: main gate | Person in black hoodie standing at main gate\n"
                  "Frame 2: Time 00:04, location: main gate | Person in black hoodie loitering at main gate\n"
                  "Frame 3: Time 09:10 | Red Mahindra Thar entering through main gate\n"
                  "Frame 4: Time 11:30, location: warehouse | Smoke near warehouse\n"
                  "Frame 5: Time 15:00, location: back fence, battery 17% | All clear\n"
                  "Frame 6: Time 22:15 | Red Mahindra Thar entering through main gate")
        txt = st.text_area("One frame per line", sample, height=200)
        if st.button("Run agent on this feed"):
            frames = parse_text_feed(txt)
            if frames:
                build(frames)
                st.rerun()
            else:
                st.error("Could not parse any frames.")
