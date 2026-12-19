# Video walkthrough script (5 to 8 min) + "samjho kaise kaam karta hai"

> Video **tumhari apni awaaz** mein hona chahiye, warna reject. Ye script word-by-word mat padhna. Points yaad karo aur apne style mein bolo. Video English mein record karo (evaluators ke liye), par samajhne ke liye niche Hinglish mein explain kiya hai.

---

## Part A: Pehle khud samjho (5 parts, 5 lines)

| Part | File | Ek line mein | Example |
|---|---|---|---|
| Perception | `agent/perception.py` | Frame ka text padh ke structured objects nikalta hai | "Blue Ford F150 entering main gate" → vehicle, blue, Ford, F150, pickup, entering, main_gate |
| Memory | `agent/memory.py` | Same object ko alag frames mein pehchanta hai (track) | F150 subah 08:10 aaya, 17:30 gaya, 21:40 phir aaya → `visits = 2` |
| Rules | `agent/rules.py` + `config.yaml` | Decide karta hai kab human ko alert bhejna hai | Raat 00:02 pe gate pe person loitering → HIGH alert + recommendation |
| Index | `agent/index.py` | Har frame SQLite mein save, time/object/zone se search | "show all truck events" → 7 rows |
| Analyst | `agent/analyst.py` | Follow-up questions ka jawab. LLM (ya built-in analyst) tools use karke index se data laata hai | "F150 kitni baar aaya?" → "2 visits, 08:10 and 21:40" |

**Sabse important baat (interview mein zaroor bolna):** Agent har frame ko alag se nahi dekhta. Memory ki wajah se pure din ka context rehta hai. Isliye wo bol sakta hai "2nd visit today" ya "tracked for 3 min". Yahi "reasoning across the whole video" hai, jiska 25% weight hai.

**Agar koi pooche "real video pe kaise chalega?"**
Sirf perception layer badlegi. YOLO boxes dega, VLM colour/make batayega. Output wahi `Detection` format mein aayega, toh memory, rules aur index jaise ke taise chalenge.

**Agar koi pooche "LLM hallucinate toh nahi karega?"**
LLM ko sirf read-only tools diye hain (search_detections, list_alerts…). System prompt bolta hai "tools ke bina jawab mat do". Aur API fail ho toh local analyst jawab deta hai.

**Agar koi pooche "scale kaise karoge?"**
Edge pe chhota detector har frame pe, mehenga VLM/LLM sirf interesting frames pe. Kafka stream, har site ka alag worker, Postgres + vector DB. Diagram `ARCHITECTURE.md` mein hai.

**3 bugs jo tests ne pakde (process dikhane ke liye best story):**
1. Parked car ka timer reset ho raha tha (drone 10 min baad wapas aata hai). Fix: vehicle same zone mein ho toh timer continue.
2. Us fix se forklift pe false alarm aaya ("180 min parked"). Fix: whitelist + regression test.
3. F150 ke visits 3 count ho rahe the (exit ko new visit gina). Fix: exit kabhi new visit start nahi karega.

---

## Part B: Video script (~7 min)

### 0:00 to 0:30 · Intro
"Hi, I'm ___. This is my Drone Security Analyst Agent for FlytBase. A drone sits in a dock, patrols a logistics yard all day, and this agent watches the telemetry and video, remembers what it saw, and only interrupts a human when something matters."

### 0:30 to 1:30 · Process (shuru mein ya end mein, ~20% time)
* Screen: PDF ke scoring weights dikhao.
* "Before prompting I noted the weights: 25% reasoning across the video, 30% innovation. So I decided to simulate frames as text, as the brief allows, and spend my time on memory and rules, where the agent actually reasons."
* Apna **first prompt** dikhao (PROCESS_LOG.md se).
* "I used an AI coding assistant to generate the first version. Then I drove it with tests. Here are three bugs the tests caught…" (Part A ke 3 bugs, 30 sec)

### 1:30 to 2:30 · Overview tab
* Shift summary banner padho.
* Map: drone path, zones (red = restricted), alert dots.
* Timeline: raat shaded hai; dotted lines = alerts.
* "Objects the agent remembers" table: F150 → V002, visits 2.

### 2:30 to 3:45 · Live replay tab (sabse important demo)
* Frame 1 se 5: person in dark hoodie. Caption badalta hai: "first sighting" → "tracked for 3 min" → HIGH loitering alert with recommendation.
* Frame ~86 (21:40): F150 entering → "2nd visit today" + after-hours alert + "entered twice" alert.
* Telemetry panel: battery, wind, altitude.

### 3:45 to 4:30 · Alerts + Event log
* Severity filter → sirf critical: fence intrusion + smoke.
* Safety alerts: battery 18%, wind 14 m/s.
* Event log: "Blue Ford F150 pickup parked at garage, 12:00." (assignment wala exact format).

### 4:30 to 5:15 · Frame index
* Quick query "Show all truck events" → 7 results.
* Time window 19:00 to 20:00 → grey sedan.
* Free text "smoke" → FTS5.
* "Every frame is in SQLite with timestamp, telemetry and detections, indexed by time, object and track."

### 5:15 to 6:15 · Ask the agent
* "What objects were in the video?"
* "How many times did the blue F150 enter?"
* "What should I do first?"
* Answer ke neeche "answered by" aur tool calls dikhao (LLM connected ho toh).

### 6:15 to 7:00 · Dynamic input / emergency test
* Test your own feed → inject: 23:55, main gate, "Blue Ford F150 pickup entering through main gate" → "3rd visit today".
* Inject: battery 10% → low-battery alert.
* "The agent reacts with the full day as context, not just this one frame."

### 7:00 to 7:30 · Scale + close
* ARCHITECTURE.md ka scaling diagram 15 sec.
* "Next: real YOLO + VLM at the perception layer, CLIP re-ID, plate recognition, and closing the loop so the agent can command the drone. Thanks!"

---

## Recording tips
* Loom ya OBS, 1080p, mic paas mein. Ek baar practice run karo.
* App pehle se khula rakho (Streamlit Cloud cold start ~30 sec leta hai).
* 8 min se zyada nahi.
