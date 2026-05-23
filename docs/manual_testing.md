# SeminarCoach — Manual Testing Guide

Use this when you want to verify specific parts of the backend work without
going through the full browser UI. All commands assume the containers are running.

```bash
export DOCKER_HOST=unix://$HOME/.colima/default/docker.sock
BASE=http://localhost:8000
```

---

## 1. Health & connectivity

```bash
# Backend health
curl -s $BASE/health
# Expected: {"status":"ok"}

# Frontend serving (nginx)
curl -s http://localhost:3000/ | grep '<title>'
# Expected: <title>SeminarCoach</title>

# nginx proxying /api/ to backend
curl -s http://localhost:3000/api/sessions
# Expected: [] (empty array, no error)

# Swagger UI (open in browser for interactive testing)
open $BASE/docs
```

---

## 2. Session lifecycle

```bash
# Create a session
curl -s -X POST $BASE/api/sessions \
  -H "Content-Type: application/json" \
  -d '{"title":"Test Session"}' | python3 -m json.tool

# Expected fields: id, title, status="idle", slide_deck_id=null

# Save the session ID
SESSION_ID="<paste id here>"

# List sessions
curl -s $BASE/api/sessions | python3 -m json.tool

# Get a single session
curl -s $BASE/api/sessions/$SESSION_ID | python3 -m json.tool
```

---

## 3. Slide upload

You need a real PDF. A minimal one-page PDF for testing:

```bash
# macOS: create a tiny PDF from a text file
echo "Test slide content for SeminarCoach" | \
  textutil -stdin -format txt -convert html -stdout | \
  cupsfilter -i text/html -o application/pdf > /tmp/test_slides.pdf 2>/dev/null

# Or just use any existing PDF you have
curl -s -X POST "$BASE/api/slides/upload/$SESSION_ID" \
  -F "file=@/tmp/test_slides.pdf" | python3 -m json.tool
```

Expected response:
```json
{
  "id": "...",
  "session_id": "...",
  "filename": "test_slides.pdf",
  "total_slides": 1,
  "slides": [
    {"index": 0, "url": "/slides/.../slide_0.png", "text_content": "..."}
  ]
}
```

Verify the PNG was created:
```bash
ls -lh data/slides/
# Should show a directory with slide_0.png inside
```

Fetch the slide image directly:
```bash
curl -s "$BASE/slides/<deck_id>/slide_0.png" -o /tmp/slide_check.png && \
  file /tmp/slide_check.png
# Expected: PNG image data
```

---

## 4. WebSocket event testing

The WebSocket can be tested with `websocat` (install with `brew install websocat`) or
with a Python script.

### Option A — websocat (one-liner per event)

```bash
# Open a persistent WS session (press Ctrl+C to close)
websocat "ws://localhost:8000/ws/$SESSION_ID"

# Then type JSON events one per line:
{"type":"session_start","session_id":"<SESSION_ID>"}
{"type":"slide_advance","session_id":"<SESSION_ID>","slide_index":1}
{"type":"session_end","session_id":"<SESSION_ID>"}
```

### Option B — Python script (full event sequence)

```python
#!/usr/bin/env python3
"""
Manual WebSocket test for SeminarCoach.
Run after creating a session and uploading slides.

Usage:
    SESSION_ID=<id> python3 docs/ws_test.py
"""
import asyncio, json, os, websockets

BASE_WS = "ws://localhost:8000"
SESSION_ID = os.environ.get("SESSION_ID", "")

async def main():
    uri = f"{BASE_WS}/ws/{SESSION_ID}"
    print(f"Connecting to {uri}")

    async with websockets.connect(uri) as ws:
        # 1. start session
        await ws.send(json.dumps({"type": "session_start", "session_id": SESSION_ID}))
        msg = await ws.recv()
        print("status_update →", json.loads(msg))

        # 2. simulate a slide advance (triggers slide feedback)
        print("\nAdvancing slide...")
        await ws.send(json.dumps({"type": "slide_advance", "session_id": SESSION_ID, "slide_index": 1}))
        msg = await ws.recv()
        print("slide_feedback →", json.dumps(json.loads(msg), indent=2))

        # 3. end session (triggers session report)
        print("\nEnding session...")
        await ws.send(json.dumps({"type": "session_end", "session_id": SESSION_ID}))
        msg = await ws.recv()
        data = json.loads(msg)
        print(f"session_report → grade={data['payload'].get('overall_grade')}")
        print(json.dumps(data['payload'], indent=2))

asyncio.run(main())
```

Save as `docs/ws_test.py` and run:
```bash
SESSION_ID=<your-session-id> python3 docs/ws_test.py
```

---

## 5. STT service (Whisper)

Test transcription directly inside the container:

```bash
docker compose exec backend python3 - <<'EOF'
from app.services.stt_service import stt_service
# Load model (already loaded at startup)
stt_service.load()
print("Whisper model loaded:", stt_service._model is not None)
EOF
```

To test actual transcription you need a real `.webm` audio file:
```bash
# Copy a webm file into the container and transcribe
docker compose cp /tmp/test_audio.webm backend:/tmp/test.webm
docker compose exec backend python3 - <<'EOF'
from app.services.stt_service import stt_service
with open("/tmp/test.webm", "rb") as f:
    audio = f.read()
text = stt_service.transcribe(audio)
print("Transcript:", repr(text))
EOF
```

---

## 6. Expression service (Gemini Vision)

```bash
docker compose exec backend python3 - <<'EOF'
import base64, urllib.request
from app.services.expression_service import expression_service

# Download a test face image
url = "https://upload.wikimedia.org/wikipedia/commons/thumb/1/14/Gatto_europeo4.jpg/220px-Gatto_europeo4.jpg"
# Use any JPEG you have locally instead:
with open("/path/to/face.jpg", "rb") as f:
    b64 = base64.b64encode(f.read()).decode()

result = expression_service.analyze_frame(b64)
print(result)
EOF
```

Expected output: `ExpressionData(dominant='neutral', confidence=0.7, eye_contact=True, note='...')`

---

## 7. QA engine (Gemini)

```bash
docker compose exec backend python3 - <<'EOF'
from app.services.qa_engine import qa_engine

# Generate questions
questions = qa_engine.generate_questions(
    qa_session_id="test-qa-id",
    transcript="Today we covered supervised learning, decision trees, and overfitting. "
               "Regularisation helps prevent overfitting by penalising model complexity.",
    slide_texts=["Supervised Learning Overview", "Decision Trees and Regularisation"],
)
for q in questions:
    print(f"[{q.question_type.value}] {q.text}")

print()

# Evaluate an answer
result = qa_engine.evaluate_answer(
    question_text="What is the purpose of regularisation?",
    expected_key_points=["prevents overfitting", "penalises complexity"],
    answer_transcript="Regularisation is used to prevent overfitting by adding a penalty term.",
)
print("Score:", result["score"])
print("Feedback:", result["feedback"])
EOF
```

---

## 8. Feedback service (Gemini)

```bash
docker compose exec backend python3 - <<'EOF'
from app.services.feedback_service import feedback_service

# Test slide feedback
result = feedback_service.generate_slide_feedback(
    slide_text="Introduction to Machine Learning: supervised vs unsupervised, model evaluation",
    transcript="So basically today um we are looking at machine learning which is basically about "
               "training models on data you know to make predictions.",
    pace_wpm=95.0,
    filler_count=4,
)
import json; print(json.dumps(result, indent=2))
EOF
```

---

## 9. TTS service (Gemini TTS)

```bash
docker compose exec backend python3 - <<'EOF'
from app.services.tts_service import tts_service
import os

path = tts_service.synthesize_question(
    session_id="test-session",
    question_idx=0,
    question_text="Can you explain the difference between supervised and unsupervised learning?",
)
print("WAV path:", path)
print("File size:", os.path.getsize(path) if path else "N/A")
EOF

# Copy the WAV out to listen to it
docker compose exec backend ls /app/data/audio/test-session/
docker compose cp backend:/app/data/audio/test-session/q0.wav /tmp/test_question.wav
open /tmp/test_question.wav   # macOS: play in QuickTime
```

---

## 10. Database inspection

```bash
# Open SQLite shell inside the container
docker compose exec backend sqlite3 /app/data/sessions/seminar.db

# Useful queries:
.tables
SELECT id, title, status, created_at FROM sessions ORDER BY created_at DESC;
SELECT id, total_slides, filename FROM slide_decks;
SELECT slide_index, pace_wpm, filler_count, coverage_score FROM segment_analyses;
SELECT text, score, feedback FROM qa_questions WHERE score IS NOT NULL;
.quit

# Or query from the host (if sqlite3 is installed):
sqlite3 data/sessions/seminar.db "SELECT * FROM sessions"
```

---

## 11. Log monitoring

```bash
# All logs
docker compose logs -f

# Backend only, no httpx noise
docker compose logs -f backend 2>&1 | grep -v "httpx\|huggingface\|HTTP Request"

# Filter by log level
docker compose logs backend 2>&1 | grep -E "ERROR|WARNING|CRITICAL"

# Watch a specific service in real time
docker compose logs -f --tail=0 backend
```

---

## End-to-end smoke test (no browser)

Run this sequence to verify the full API stack in ~2 minutes:

```bash
export DOCKER_HOST=unix://$HOME/.colima/default/docker.sock
BASE=http://localhost:8000

# 1. Health
curl -sf $BASE/health > /dev/null && echo "✓ health"

# 2. Create session
SESSION=$(curl -sf -X POST $BASE/api/sessions \
  -H "Content-Type: application/json" \
  -d '{"title":"Smoke Test"}' | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])")
echo "✓ session: $SESSION"

# 3. Upload a PDF (use any PDF)
DECK=$(curl -sf -X POST "$BASE/api/slides/upload/$SESSION" \
  -F "file=@/path/to/any.pdf" | python3 -c "import sys,json;print(json.load(sys.stdin)['id'])")
echo "✓ deck: $DECK"

# 4. Check slide PNG served
SLIDE_URL=$(curl -sf "$BASE/api/sessions/$SESSION" | \
  python3 -c "import sys,json;d=json.load(sys.stdin);print(d['slide_deck']['slides'][0]['url'])")
curl -sf "$BASE$SLIDE_URL" -o /tmp/smoke_slide.png && echo "✓ slide PNG served"

# 5. Verify session status
STATUS=$(curl -sf "$BASE/api/sessions/$SESSION" | \
  python3 -c "import sys,json;print(json.load(sys.stdin)['status'])")
echo "✓ session status: $STATUS"   # should be 'ready'

echo ""
echo "All checks passed. Open http://localhost:3000 to test the UI."
```
