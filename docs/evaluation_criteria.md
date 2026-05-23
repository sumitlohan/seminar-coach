# SeminarCoach — Evaluation Criteria & Methodology

This document explains exactly what SeminarCoach evaluates, how each dimension is
measured, and why it matters. The framework is built from the professional delivery
guidelines used by expert seminar coaches, extended with AI-powered real-time sensing.

---

## Who is the evaluation designed for?

SeminarCoach is calibrated for **technical seminar presenters** — practitioners
presenting to a student audience at universities and colleges (Computer Engineering,
IT, Data Science, and related disciplines from 1st-year undergraduates to postgraduate
researchers). The audience profile you set before each session (audience type + technical
level + optional context) directly influences:

- The **vocabulary and depth** of Q&A questions generated
- The **simplicity score** — whether jargon is explained appropriately
- The **report** — recommendations are framed for your specific audience

---

## What we measure: the three pillars

### 1. Technical

| Dimension | What it measures | How we measure it |
|---|---|---|
| **Clarity** | Clear speech, logical structure, easy-to-follow explanations | Transcript analysis via Gemini |
| **Pace & Flow** | Speaking speed (ideal 120–160 WPM); smooth slide-to-slide transitions with verbal connectors | WPM computed from transcript + duration; Gemini checks for connector phrases |
| **Vocabulary** | Appropriate word choice; technical terms used precisely | Gemini transcript analysis against audience level |
| **Simplicity** | Complex ideas made accessible; jargon explained; matches audience level | Gemini + audience profile calibration |

**Practical target:** Your per-slide feedback card will flag if pace is outside the
120–160 WPM ideal band and whether verbal connectors (e.g. *"Now that we understand X,
let's look at Y…"*) were used to transition into the slide.

---

### Per-Slide Coverage Score — Depth, not Breadth

The **Coverage Score** shown on each slide's feedback card measures how **deeply** the presenter
explained the slide's concepts — it is NOT a checklist of bullet points mentioned.

| Score | What it means |
|---|---|
| **≥ 0.75** | Explained WHY + HOW + provided an example/analogy beyond the slide text; adequate time spent |
| **0.50–0.74** | Explained most key ideas but missed depth on at least one; or time was a bit short |
| **0.30–0.49** | Mostly paraphrased the slide text; insufficient elaboration; or very short time on a complex slide |
| **< 0.30** | Essentially read the bullets without explaining them; or extremely brief for a complex topic |

**Hard rules applied during scoring:**
- A slide covered in **under 45 seconds** for a non-trivial topic is automatically capped at **≤ 0.40** regardless of transcript content.
- Simply naming all the bullet points without explaining them scores **≤ 0.30**.
- A strong introduction slide must include *why the topic matters* and *what students will learn* — not just the topic title.

**What earns a high coverage score:**
- Explaining WHY a concept works, not just WHAT it is
- Going beyond the slide text with a concrete example, analogy, or real-world scenario
- Connecting the concept to a job interview scenario or practical application ("So What?" factor)
- Spending enough time that a student who missed the slide could still learn from the audio alone

---

### 2. Presence

| Dimension | What we measure | How we measure it |
|---|---|---|
| **Energy** | Enthusiasm and vitality; avoids flat monotone delivery | Expression analysis (Gemini Vision on webcam frames) |
| **Confidence** | Authoritative, well-prepared delivery; low filler-word use | Filler word count (local) + expression dominant label |
| **Body Language** | Eye contact with camera; expressive gestures; open posture | Gemini Vision: `eye_contact` bool + dominant expression per frame |
| **Professionalism** | On-topic, structured, appropriate educational tone | Gemini transcript review; no company branding, no career advice |

**Practical target:** The expression bar in the live session view updates every ~15
seconds. "Confident" and "Engaged" are the target dominant states. The session report
aggregates eye contact % and expression distribution across all slides.

---

### 3. Engagement

| Dimension | What we measure | How we measure it |
|---|---|---|
| **Interaction Ability** | "So What?" framing — explicitly connecting concepts to real-world value, jobs, or interviews; use of anticipatory/rhetorical questions | Gemini per-slide check: `so_what_present`, `audience_engagement_present` |
| **Use of Pauses** | Strategic micro-pauses after key concepts; not rushing through content | Inferred from pace analysis + delivery note |
| **Q&A Handling** | Complete, accurate answers; graceful handling of difficult/off-topic questions; no career advice | Q&A answer scoring (0–1 per question) + follow-up tracking |

**Practical target:** After each slide, the feedback card shows four green/red pill
indicators:
- **"So What?"** — did you connect the concept to practical value?
- **Connector** — did you bridge from the previous slide verbally?
- **Engagement** — did you use a rhetorical or anticipatory question?
- **Story** — did you use a personal example or narrative?

---

## The rating scale

Every dimension is scored 0.0–1.0 by Gemini at session end, then mapped to a percentage
in the report's **Evaluation Dimensions** panel.

| Score band | Label |
|---|---|
| 80–100% | Strong |
| 55–79% | Good — some room to improve |
| 0–54% | Needs focus |

The **Overall Grade** (A–F) is derived from a weighted combination of delivery score,
content score, and Q&A score.

---

## Q&A evaluation

Q&A questions are calibrated to the **slide position** (how far through the deck you
are when you trigger Q&A) and the **audience profile**:

| Slide phase | Coverage fraction | Question style | Count |
|---|---|---|---|
| Intro | 0–20% | Factual recall, clarification | 2–3 |
| Core | 20–70% | Conceptual, application, factual | 3–4 |
| Deep | 70–90% | Critical, application, conceptual | 4–5 |
| Conclusion | 90–100% | Synthesis, application | 2–3 |

Each answer is evaluated for:
- **Score (0–1)** — completeness and accuracy
- **Feedback** — one specific, constructive sentence
- **Follow-up** — generated if the answer is vague/partial (score < 0.8)
- **Model answer hint** — shown if score < 0.5

### Follow-up tracking

The coach allows **at most 2 follow-up questions per root question**. When the 2nd
follow-up is reached, a banner appears: *"This is the 2nd follow-up on this question.
Try to give more complete answers upfront."*

At the end of Q&A, the **follow-up summary** shows how many questions needed follow-ups
and how many hit the 2-follow-up cap. This is a direct signal of preparation quality.

---

## What we do NOT evaluate (and why)

| Item | Why not measured |
|---|---|
| Professional attire | No visual classification for clothing |
| Background cleanliness | Not in scope for current vision analysis |
| Zoom poll setup | Requires moderator integration outside current scope |
| Timing to 25–35 min | Session duration is tracked and shown; the presenter decides pacing |
| Live demo quality | Presenter controls switching to external apps |
| Speaker notes quality | Not observable from audio/video |
| Pre-session moderator alignment | Preparation step before session — not observable |

The session report's **Recommendations** section is generated to address **every dimension
that scored below 60%** — not capped at a fixed number. If 7 dimensions are weak, you get
7 specific, actionable recommendations sorted by severity (most critical first).

Each recommendation follows this format:
> **Dimension Name** — _specific problem observed_ + _concrete technique from the guidelines to fix it_

No generic advice ("practise more") is allowed — every recommendation cites a specific technique
(verbal connectors, So What? framing, strategic pauses, etc.).

---

## Audience calibration detail

When you set an audience profile, the following changes:

**For Q&A question generation:**

| Technical Level | Effect |
|---|---|
| Beginner | Simple, jargon-free questions; focus on foundational recall |
| Intermediate | Moderate technical depth; expects reasoned explanations |
| Advanced | Full technical depth; edge cases, counter-arguments, precise detail |

**For the session report:**
- The `simplicity` dimension is scored relative to the stated audience level
- Report recommendations reference the audience (e.g. "For a postgrad audience, consider deeper derivation of...")

**Audience types** (mapped to typical knowledge expectations):
- **1st–2nd yr UG** — Very foundational; no domain prerequisites
- **3rd–4th yr UG** — Some domain knowledge; ready for application questions
- **Postgrad / Research** — Strong domain knowledge; expect rigour and nuance
- **Industry Professional** — Applied focus; value practical real-world framing
- **Mixed** — Safe default; balanced difficulty; ensure jargon is always explained

---

## Mapping to the moderator rating sheet

The 15-item moderator rating sheet maps directly to SeminarCoach dimensions:

| Moderator item | SeminarCoach dimension |
|---|---|
| Clarity of Speaking | `clarity` |
| Flow | `pace_flow` |
| Tone | `energy` |
| Pace | `pace_flow` + per-slide WPM |
| Pauses | `use_of_pauses` |
| Body Language | `body_language` (expression analysis) |
| Vocabulary | `vocabulary` |
| Simplicity | `simplicity` |
| Professionalism | `professionalism` |
| Energy | `energy` |
| Confidence | `confidence` |
| Readiness and Presentation skills | aggregated delivery + content score |
| Quality of Presentation | content score |
| Ability to Answer Questions | Q&A score + `qa_handling` |
| Interaction Ability | `interaction_ability` |

---

## Data sources summary

| Signal | Source | Frequency |
|---|---|---|
| Transcript text | faster-Whisper (local, CPU) | Every ~5 seconds of speech |
| WPM + filler words | Local word-count computation | Per slide (on advance) |
| Facial expression + eye contact | Gemini Vision (webcam JPEG frames) | Every ~15 seconds |
| Per-slide feedback (coverage, delivery, guidelines check) | Gemini Flash | On slide advance |
| Q&A question generation | Gemini Flash (slide + transcript aware) | On Q&A trigger |
| Q&A answer evaluation | Gemini Flash | On each answer submission |
| Session report + dimension scores | Gemini Flash | On session end |
