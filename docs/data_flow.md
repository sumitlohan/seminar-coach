# SeminarCoach — Data Flow & Architecture

## What it is

An AI-powered seminar practice tool. The presenter speaks to their webcam while
SeminarCoach watches: transcribing speech (local Whisper), analysing facial expressions
(Gemini Vision), and generating post-slide delivery feedback (Gemini Flash). At any
point the presenter can trigger a mock Q&A — Gemini generates questions, speaks them
aloud via TTS, and evaluates the spoken answers. At the end a full session report is
generated.

---

## Storage

| Data | Where | Survives restart? |
|---|---|---|
| Session metadata, slide deck, QA scores | SQLite at `/app/data/sessions/seminar.db` | Yes (volume mount) |
| Slide PNG images | `/app/data/slides/{deck_id}/slide_N.png` | Yes |
| TTS WAV audio (Q&A questions) | `/app/data/audio/{session_id}/qN.wav` | Yes |
| Whisper model weights | `/app/data/models/` | Yes (downloaded once on first run) |
| In-flight session state (transcripts, buffers) | `SessionState` dataclass in WebSocket handler | No |

The `./data/` directory on the host is bind-mounted into both the volume and the
container, so all files survive `docker compose restart`.

---

## Component map

```
Browser (React/Vite)
│
│   HTTP  POST /api/sessions         → create session, get session_id
│   HTTP  POST /api/slides/upload    → PDF → PNG rendering, saved to disk
│
│   WebSocket  /ws/{session_id}       ← single persistent connection per session
│   │  client → server events:
│   │     session_start   audio_chunk   video_frame
│   │     slide_advance   qa_trigger    answer_done   session_end
│   │  server → client events:
│   │     status_update   transcript_update  expression_update
│   │     slide_feedback  qa_question        qa_evaluation
│   │     qa_complete     session_report     error
│   │
│   HTTP  GET /slides/{deck_id}/slide_N.png  → slide images (nginx → backend static)
│   HTTP  GET /audio/{session_id}/qN.wav    → TTS audio (nginx → backend static)
│
nginx (port 3000) ──── proxies all /api/, /ws/, /slides/, /audio/ to backend:8000
                        serves React SPA from /
│
FastAPI backend (port 8000)
├── app/api/sessions.py   REST CRUD for sessions
├── app/api/slides.py     PDF upload + PyMuPDF rendering
├── app/api/ws.py         WebSocket hub — all real-time logic
│
├── app/services/
│   ├── stt_service.py        faster-whisper (local, CPU)
│   ├── tts_service.py        Gemini TTS (Q&A question audio)
│   ├── expression_service.py Gemini Vision (video frame analysis)
│   ├── feedback_service.py   Gemini Flash (slide feedback + session report)
│   └── qa_engine.py          Gemini Flash (question generation + answer evaluation)
│
└── app/db/database.py    aiosqlite context manager, schema init
```

---

## Full data flow — step by step

### 1 — Setup (`POST /api/sessions`, `POST /api/slides/upload/{session_id}`)

```
Browser: Create Session
  POST /api/sessions  {"title": "ML Fundamentals"}
      │
      ▼
  sessions.py: create_session()
    INSERT INTO sessions (id, title, status='idle', ...)
    Returns: {id, title, status, ...}

Browser: Upload PDF
  POST /api/slides/upload/{session_id}  (multipart, the PDF file)
      │
      ▼
  slides.py: upload_slides()
    slide_service.process_pdf(file_bytes)
      → fitz.open(PDF)  ← PyMuPDF
      → for each page: render at 1.5× zoom → JPEG bytes → save as slide_N.png
      → extract text content per page
      → return SlideDeck with SlideInfo list
    INSERT INTO slide_decks (id, slides_json, ...)
    UPDATE sessions SET slide_deck_id = ..., status = 'ready'
    Returns: SlideDeck (list of {index, url, text_content})
```

Slides are now served as static files directly at `/slides/{deck_id}/slide_N.png`.

---

### 2 — Session start (WebSocket `session_start`)

```
Browser: opens WebSocket at ws://host/ws/{session_id}
  server: _init_state()
    SELECT * FROM sessions WHERE id = ?
    SELECT slides_json FROM slide_decks WHERE id = ?
    Build SessionState(session_id, slide_deck_slides=[SlideInfo...])

Browser sends: {"type": "session_start", "session_id": "..."}
  server: _handle_session_start()
    UPDATE sessions SET status='presenting', started_at=now
    send: {"type": "status_update", "payload": {"status": "presenting"}}
```

---

### 3 — Presentation loop

#### Audio chunks (every 2 seconds from browser MediaRecorder)
```
Browser sends: {"type": "audio_chunk", "data": "<base64 webm/opus>"}
  server: _handle_audio_chunk()
    if status == 'qa_active': accumulate in qa_answer_audio buffer (not transcribed yet)
    else: append decoded bytes to audio_buffer
          if buffer age ≥ 10s AND buffer not empty:
            _flush_audio_to_transcript()
              stt_service.transcribe(audio_bytes)  ← faster-whisper, CPU
                writes temp .webm → WhisperModel.transcribe() → text
              slide_transcripts[current_slide].append(text)
              send: {"type": "transcript_update", "payload": {"text": "...", "source": "presentation"}}
```

#### Video frames (every 5 seconds from browser ImageCapture)
```
Browser sends: {"type": "video_frame", "data": "<base64 jpeg>"}
  server: _handle_video_frame()
    frame_count++ ; only runs on every 3rd frame (_EXPRESSION_EVERY_N_FRAMES=3)
    expression_service.analyze_frame(image_b64)
      → Gemini Vision (gemini-2.5-flash) with base64 JPEG
      → returns JSON: {dominant, confidence, eye_contact, note}
    slide_expressions[current_slide].append(result)
    send: {"type": "expression_update", "payload": {dominant, confidence, eye_contact, note}}
```

#### Slide advance
```
Browser sends: {"type": "slide_advance", "slide_index": 2}
  server: _handle_slide_advance()
    _flush_audio_to_transcript()          ← drain remaining audio for completed slide
    _generate_slide_feedback(prev_idx)
      analyze_transcript_metrics(transcript, duration)  ← WPM + filler word count, pure Python
      feedback_service.generate_slide_feedback(slide_text, transcript, wpm, fillers)
        → Gemini Flash → JSON {coverage_score, coverage_note, delivery_note, overall}
      save SegmentAnalysis to DB
      send: {"type": "slide_feedback", "payload": {pace_wpm, filler_count, coverage_score, ...}}
    current_slide_index = new_idx
    UPDATE sessions SET current_slide_index = new_idx
```

---

### 4 — Q&A mode (WebSocket `qa_trigger`)

```
Browser sends: {"type": "qa_trigger"}
  server: _handle_qa_trigger()
    status = 'qa_active'
    UPDATE sessions SET status='qa_active'
    _flush_audio_to_transcript()

    Collect transcripts for all slides since last Q&A
    send: {"type": "status_update", "payload": {"status": "qa_active"}}

    qa_engine.generate_questions(qa_id, combined_transcript, slide_texts)
      → Gemini Flash → JSON array of 4-5 questions [{text, type, expected_key_points}]

    INSERT INTO qa_sessions (id, session_id, trigger_slide_index, ...)

    _ask_next_question(q[0])
      tts_service.synthesize_question(session_id, idx, question_text)
        → Gemini TTS → PCM bytes → WAV file at /app/data/audio/{session_id}/qN.wav
        → returns URL path string
      send: {"type": "qa_question", "payload": {index, total, text, type, audio_url}}

    [Browser autoplays WAV, user clicks "Start Answering"]

    Browser records answer audio, sends audio_chunks (accumulated in qa_answer_audio)

    Browser sends: {"type": "answer_done"}
      server: _handle_answer_done()
        stt_service.transcribe(qa_answer_audio)  ← Whisper
        send: {"type": "transcript_update", "payload": {"source": "answer", "text": "..."}}

        qa_engine.evaluate_answer(question, expected_points, answer_text)
          → Gemini Flash → JSON {score, feedback, follow_up, model_answer_hint}

        INSERT OR REPLACE INTO qa_questions (score, feedback, ...)
        send: {"type": "qa_evaluation", "payload": {score, feedback, follow_up, hint}}

        if follow_up exists AND score < 0.8:
          inject follow-up as a new question in the queue
        
        qa_question_idx++
        if more questions: _ask_next_question()
        else: _finish_qa()
          UPDATE qa_sessions SET status='completed'
          UPDATE sessions SET status='presenting'
          send: {"type": "qa_complete", "payload": {avg_score, questions_count}}
```

---

### 5 — Session end (WebSocket `session_end`)

```
Browser sends: {"type": "session_end"}
  server: _handle_session_end()
    _flush_audio_to_transcript()
    _generate_slide_feedback(current_slide)  ← final slide

    feedback_service.generate_session_report(
        session_id, completed_segments, completed_qa_sessions, duration_minutes)
      → Gemini Flash → JSON {overall_grade, delivery_score, content_score, qa_score,
                              top_recommendations, summary}
      → builds SessionReport with per-slide SlideScore + per-question QAScore

    UPDATE sessions SET status='ended', ended_at=now
    send: {"type": "session_report", "payload": SessionReport}
    [Browser switches to report view]
```

---

## AI model usage

| Task | Model | When |
|---|---|---|
| Expression analysis | `gemini-2.5-flash` (Vision) | Every 3rd video frame (~15s) |
| Presentation transcription | `faster-whisper small` (local) | Every 10s during presentation + answer |
| Post-slide feedback | `gemini-2.5-flash` | On every slide advance |
| Q&A question generation | `gemini-2.5-flash` | On qa_trigger |
| Q&A TTS (voice question) | `gemini-2.5-flash-preview-tts` | Per question |
| Answer transcription | `faster-whisper small` (local) | On answer_done |
| Answer evaluation | `gemini-2.5-flash` | On answer_done |
| Session report | `gemini-2.5-flash` | On session_end |

Fallback chain for LLM calls: `gemini-2.5-flash → gemini-2.0-flash-lite → gemini-2.0-flash`
(applied automatically on 429 quota errors or 5xx server errors with 5s/15s/30s backoff).

---

## Why is some state in-memory?

`SessionState` (transcripts, expression readings, audio buffers, the active QA) lives
in memory for the lifetime of the WebSocket connection. This is intentional for the POC:

- **No serialisation overhead** — audio bytes and partial transcript lists don't need to
  round-trip through SQLite on every 2-second chunk.
- **Clean scope** — if the WebSocket disconnects, the in-flight state is garbage collected.
  The DB already has what it needs for the report.
- **Easy to extend** — the `completed_segments` list that feeds the report is already
  accumulated in `SessionState`; moving it to the DB is a trivial refactor.
