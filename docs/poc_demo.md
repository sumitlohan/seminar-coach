# SeminarCoach — POC Demo Walkthrough

This guide walks through the full system end-to-end.
Follow each step in order.

**Prerequisites:**
- Docker running (Colima or Docker Desktop)
- `GEMINI_API_KEY` set in `.env`
- A PDF of your slides (export your PPTX as PDF)

---

## Step 0 — Start the containers

```bash
export DOCKER_HOST=unix://$HOME/.colima/default/docker.sock   # macOS with Colima
cd /Users/sanyam/Documents/work/seminar-coach
docker compose up --build -d
docker compose logs -f   # watch startup; Ctrl+C to stop tailing
```

First-run takes ~3–5 minutes: Docker builds the images and the Whisper `small` model
(~150 MB) is downloaded from HuggingFace on backend startup.

Expected final log lines:
```
backend-1  | STTService: model ready.
backend-1  | SeminarCoach ready.
backend-1  | INFO:     Application startup complete.
frontend-1 | nginx: start worker processes
```

> **Changed `.env`?**  Run `docker compose restart` — no rebuild needed.

---

## Step 1 — Open the app

```
http://localhost:3000
```

You'll see the SeminarCoach setup screen. Or check the backend API directly:

```bash
curl http://localhost:8000/health
# {"status":"ok"}
```

Interactive API docs (test any endpoint from the browser):
```
http://localhost:8000/docs
```

---

## Step 2 — Create a session

In the browser:
1. Enter a session title (e.g. "Machine Learning Fundamentals")
2. Click **Create Session →**

Or via curl:
```bash
SESSION=$(curl -s -X POST http://localhost:8000/api/sessions \
  -H "Content-Type: application/json" \
  -d '{"title":"ML Fundamentals"}' | python3 -c "import sys,json; print(json.load(sys.stdin)['id'])")
echo "Session ID: $SESSION"
```

The session starts in `idle` status. Nothing has touched Gemini yet.

---

## Step 3 — Upload slides (PDF)

In the browser:
1. Click the upload area
2. Select your PDF file
3. Wait for the ✓ confirmation showing how many slides were loaded

Or via curl:
```bash
curl -s -X POST "http://localhost:8000/api/slides/upload/$SESSION" \
  -F "file=@/path/to/your/slides.pdf"
```

Behind the scenes PyMuPDF renders each page to a PNG at 1.5× zoom.
The browser then displays them from `/slides/{deck_id}/slide_N.png`.

**Note:** Only PDF is supported — export your PPTX as PDF first
(File → Export → PDF in PowerPoint/Keynote).

---

## Step 4 — Start the session

In the browser:
1. Click **Start Practice Session ▶**
2. Grant camera + microphone permissions when prompted

The WebSocket connects, your camera feed appears on the right, and status
changes to **Presenting** (green badge).

What starts happening automatically:
- **Audio** is captured in 2-second chunks and buffered for transcription
- **Video frames** are captured every 5 seconds and sent to Gemini Vision for expression analysis
- Your running transcript appears in the feedback panel

---

## Step 5 — Present a slide

Talk through your slide normally. You'll see:
- **Transcript** building up in the right panel in near-real-time (10s flush interval)
- **Expression bar** updating every ~15 seconds (every 3rd frame)

When you're ready to move on, click **→** (next slide).

The backend immediately:
1. Flushes any remaining audio to Whisper
2. Calls Gemini for a **post-slide feedback card** showing:
   - WPM pace (ideal 120–160)
   - Filler word count
   - Coverage score (0–1)
   - Delivery note + actionable suggestion

Repeat for each slide.

---

## Step 6 — Trigger Q&A

Click **❓ Take Questions** in the top bar.

The backend:
1. Collects all transcript text since the last Q&A (or session start)
2. Calls Gemini to generate 4–5 questions (factual / conceptual / application / critical / clarification mix)
3. Speaks the first question aloud via Gemini TTS

In the browser, the Q&A panel appears with:
- Question text + type badge
- Audio player (autoplays the TTS question)

To answer:
1. Click **🎤 Start Answering**
2. Speak your answer
3. Click **✓ Done Answering**

Whisper transcribes the answer, Gemini evaluates it and shows:
- Score (0–1)
- Specific feedback
- Follow-up question (if your answer was partial/vague)
- Model answer hint (if score < 0.5)

The next question loads automatically. After all questions are answered, status
returns to **Presenting**.

---

## Step 7 — End the session

Click **End Session** (red button, top right).

The backend:
1. Generates feedback for the last slide
2. Calls Gemini to produce a **Session Report** covering:
   - Overall grade (A–F)
   - Delivery score, content score, Q&A score
   - Top 3 actionable recommendations
   - Per-slide breakdown (pace, fillers, coverage, feedback)
   - Q&A scorecard with per-question scores

The browser switches to the report view. Click **New Session** to start over.

---

## What the demo proves

| Capability | Where to see it |
|---|---|
| Live transcript from microphone | Feedback panel, right column |
| Facial expression analysis | Expression bar below the camera feed |
| Post-slide delivery feedback | Feedback card that appears on each slide advance |
| AI Q&A question generation | Q&A panel after clicking Take Questions |
| TTS voice questions | Audio plays automatically in Q&A panel |
| Answer evaluation with scoring | Evaluation card after Done Answering |
| Follow-up cross-questioning | Appears automatically when score < 0.8 |
| Full session report with grade | Report view after End Session |
| Slide PNG rendering from PDF | Slide viewer, left column |
| Runs fully local via Docker | No cloud accounts beyond Gemini API key |

---

## Quick command reference

```bash
# Start / stop
export DOCKER_HOST=unix://$HOME/.colima/default/docker.sock
cd /Users/sanyam/Documents/work/seminar-coach
docker compose up --build -d       # first run (builds images + downloads Whisper)
docker compose up -d               # subsequent runs
docker compose down
docker compose restart             # reload .env without rebuild
docker compose logs -f             # live logs

# Rebuild after code changes
docker compose build backend && docker compose up -d

# API shortcuts
curl http://localhost:8000/health
curl http://localhost:8000/api/sessions
open http://localhost:8000/docs    # Swagger UI

# Inspect data
ls -lh data/slides/                # rendered PNG decks
ls -lh data/audio/                 # TTS WAV files
ls -lh data/sessions/seminar.db    # SQLite
```

---

## Common issues

**First-run slow start (30–90s)**
The Whisper model downloads ~150 MB from HuggingFace on the first run.
Subsequent starts are instant (model cached in `./data/models/`).

**Camera/mic permission denied**
Click the lock icon in your browser's address bar and allow camera + microphone.
The app can't start a session without media access.

**"Connecting…" WebSocket never connects**
Check `docker compose logs backend` for errors. If the backend crashed, restart it:
```bash
docker compose restart backend
```

**429 quota errors on Gemini**
The free Gemini tier is ~1500 requests/day. Each practice session uses roughly:
- 1 expression analysis per 15s of presentation
- 1 LLM call per slide advance
- ~10 LLM calls + 5 TTS calls per Q&A round

The server retries automatically through the fallback chain
(`gemini-2.5-flash → gemini-2.0-flash-lite → gemini-2.0-flash`).
If all models are exhausted, wait until midnight Pacific for quota reset.

**Slide upload fails with "Only PDF supported"**
Export from PowerPoint: File → Export → PDF.
Export from Keynote: File → Export To → PDF.

**TTS question has no audio / audio doesn't play**
Gemini TTS may occasionally return an error. The question text is still shown —
you can read it and answer. Check `docker compose logs backend | grep TTS` for details.
