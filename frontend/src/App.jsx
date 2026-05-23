import React, { useState, useCallback, useRef } from 'react'
import { SlideViewer } from './components/SlideViewer.jsx'
import { VideoCapture } from './components/VideoCapture.jsx'
import { FeedbackPanel } from './components/FeedbackPanel.jsx'
import { QAMode } from './components/QAMode.jsx'
import { SessionReport } from './components/SessionReport.jsx'
import { useWebSocket } from './hooks/useWebSocket.js'
import { useMediaStream, useMicPermission } from './hooks/useMediaStream.js'

const API = ''  // relative — proxied by nginx / vite dev server

export default function App() {
  // ── App-level state ──────────────────────────────────────────────────────
  const [view, setView] = useState('setup')        // setup | session | report
  const [sessionId, setSessionId] = useState(null)
  const [sessionTitle, setSessionTitle] = useState('')
  const [slides, setSlides] = useState([])
  const [currentSlide, setCurrentSlide] = useState(0)

  const [sessionStatus, setSessionStatus] = useState('idle')  // idle|presenting|qa_active|ended
  const [transcript, setTranscript] = useState('')
  const [expression, setExpression] = useState(null)
  const [feedbacks, setFeedbacks] = useState([])

  // Q&A state
  const [qaQuestion, setQaQuestion] = useState(null)
  const [qaEvaluation, setQaEvaluation] = useState(null)
  const [qaComplete, setQaComplete] = useState(null)
  const [isAnswering, setIsAnswering] = useState(false)
  const [answerTranscript, setAnswerTranscript] = useState('')

  // Report
  const [report, setReport] = useState(null)

  // UI state
  const [uploading, setUploading] = useState(false)
  const [error, setError] = useState(null)
  const fileInputRef = useRef(null)

  // ── WebSocket ────────────────────────────────────────────────────────────
  const handleWsMessage = useCallback((msg) => {
    switch (msg.type) {
      case 'status_update':
        setSessionStatus(msg.payload?.status)
        if (msg.payload?.status === 'qa_active') {
          setQaQuestion(null)
          setQaEvaluation(null)
          setQaComplete(null)
          setAnswerTranscript('')
        }
        break

      case 'transcript_update':
        if (msg.payload?.source === 'answer') {
          // Store the answer transcript so QAMode can show it alongside the evaluation
          setAnswerTranscript(msg.payload.text)
        } else {
          setTranscript(prev => (prev ? prev + ' ' + msg.payload.text : msg.payload.text).trim())
        }
        break

      case 'expression_update':
        setExpression(msg.payload)
        break

      case 'slide_feedback':
        setFeedbacks(prev => [...prev, msg.payload])
        setTranscript('')  // reset for next slide
        break

      case 'qa_question':
        setQaQuestion(msg.payload)
        setQaEvaluation(null)
        setIsAnswering(false)
        setAnswerTranscript('')
        break

      case 'qa_evaluation':
        setQaEvaluation(msg.payload)
        setIsAnswering(false)
        break

      case 'qa_complete':
        setQaComplete(msg.payload)
        setQaQuestion(null)
        setSessionStatus('presenting')
        // If Q&A generation failed (e.g. Gemini API error), surface the reason
        if (msg.payload?.error) {
          setError('Q&A unavailable: ' + msg.payload.error)
        }
        break

      case 'session_report':
        setReport(msg.payload)
        setView('report')
        break

      case 'error':
        setError(msg.payload?.message ?? 'Unknown error')
        break
    }
  }, [])

  const { send, connected } = useWebSocket(sessionId, handleWsMessage)

  // ── Media stream ─────────────────────────────────────────────────────────
  const { start: startMedia, stop: stopMedia, setVideoRef, recording,
          startAnswerRecording, stopAnswerRecording } = useMediaStream(sessionId, send)
  const micPermission = useMicPermission()

  // ── Setup handlers ────────────────────────────────────────────────────────
  async function handleCreateSession() {
    if (!sessionTitle.trim()) return
    setError(null)
    try {
      const res = await fetch(`${API}/api/sessions`, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json' },
        body: JSON.stringify({ title: sessionTitle }),
      })
      const data = await res.json()
      setSessionId(data.id)
    } catch (e) {
      setError('Failed to create session: ' + e.message)
    }
  }

  async function handleUploadSlides(e) {
    const file = e.target.files?.[0]
    if (!file || !sessionId) return
    if (!file.name.toLowerCase().endsWith('.pdf')) {
      setError('Please upload a PDF file. Export your PPTX as PDF first.')
      return
    }
    setUploading(true)
    setError(null)
    try {
      const form = new FormData()
      form.append('file', file)
      const res = await fetch(`${API}/api/slides/upload/${sessionId}`, { method: 'POST', body: form })
      if (!res.ok) {
        const err = await res.json()
        throw new Error(err.detail ?? 'Upload failed')
      }
      const deck = await res.json()
      setSlides(deck.slides)
    } catch (e) {
      setError('Upload failed: ' + e.message)
    } finally {
      setUploading(false)
    }
  }

  async function handleStartSession() {
    setError(null)
    try {
      await startMedia()
    } catch (e) {
      // getUserMedia failed — stay on setup screen and explain why
      const msg = e.name === 'NotAllowedError'
        ? 'Microphone access was denied. Please allow microphone access in your browser and system settings, then try again.'
        : 'Could not start camera/microphone: ' + e.message
      setError(msg)
      console.error('[SeminarCoach] startMedia failed:', e)
      return   // do NOT switch to session view — no recording would happen
    }
    setView('session')
    send({ type: 'session_start', session_id: sessionId })
  }

  // ── Session handlers ──────────────────────────────────────────────────────
  function handleAdvance() {
    const next = currentSlide + 1
    send({ type: 'slide_advance', session_id: sessionId, slide_index: next })
    setCurrentSlide(next)
  }

  function handleBack() {
    const prev = currentSlide - 1
    send({ type: 'slide_advance', session_id: sessionId, slide_index: prev })
    setCurrentSlide(prev)
  }

  function handleTakeQuestions() {
    send({ type: 'qa_trigger', session_id: sessionId })
  }

  function handleStartAnswer() {
    setIsAnswering(true)
    startAnswerRecording()
  }

  function handleAnswerDone() {
    setIsAnswering(false)
    stopAnswerRecording()
  }

  function handleEndSession() {
    send({ type: 'session_end', session_id: sessionId })
    stopMedia()
  }

  function handleNewSession() {
    setView('setup')
    setSessionId(null)
    setSessionTitle('')
    setSlides([])
    setCurrentSlide(0)
    setSessionStatus('idle')
    setTranscript('')
    setExpression(null)
    setFeedbacks([])
    setQaQuestion(null)
    setQaEvaluation(null)
    setQaComplete(null)
    setAnswerTranscript('')
    setReport(null)
    setError(null)
  }

  // ── Render: Setup ────────────────────────────────────────────────────────
  if (view === 'setup') {
    return (
      <div style={setupStyles.page}>
        <div style={setupStyles.card}>
          <div style={setupStyles.logo}>🎓</div>
          <h1 style={setupStyles.title}>SeminarCoach</h1>
          <p style={setupStyles.sub}>AI-powered seminar practice with live feedback and Q&A simulation</p>

          {error && <div style={setupStyles.error}>{error}</div>}

          <div style={setupStyles.form}>
            <label style={setupStyles.label}>Session Title</label>
            <input
              style={{ width: '100%' }}
              placeholder="e.g. Machine Learning Fundamentals"
              value={sessionTitle}
              onChange={e => setSessionTitle(e.target.value)}
              onKeyDown={e => e.key === 'Enter' && handleCreateSession()}
            />

            {!sessionId ? (
              <button className="btn-primary" onClick={handleCreateSession} disabled={!sessionTitle.trim()}>
                Create Session →
              </button>
            ) : (
              <>
                <div style={setupStyles.sessionTag}>
                  <span style={{ color: 'var(--accent2)' }}>✓</span> Session created
                  <span style={{ color: 'var(--text2)', fontSize: 11, marginLeft: 6 }}>{sessionId.slice(0, 8)}…</span>
                </div>

                <label style={setupStyles.label}>
                  Upload Slides <span style={{ color: 'var(--text2)', fontWeight: 400 }}>(PDF only — export PPTX as PDF)</span>
                </label>
                <div style={setupStyles.uploadArea} onClick={() => fileInputRef.current?.click()}>
                  {uploading
                    ? <span style={{ color: 'var(--text2)' }}>Uploading…</span>
                    : slides.length > 0
                      ? <span style={{ color: 'var(--accent2)' }}>✓ {slides.length} slides loaded</span>
                      : <span style={{ color: 'var(--text2)' }}>Click to upload PDF</span>
                  }
                  <input ref={fileInputRef} type="file" accept=".pdf" style={{ display: 'none' }} onChange={handleUploadSlides} />
                </div>

                <MicStatus state={micPermission} />

                <button
                  className="btn-success"
                  onClick={handleStartSession}
                  disabled={slides.length === 0 || (!connected && sessionId)}
                  style={{ width: '100%', padding: '12px 0', fontSize: 15 }}
                >
                  Start Practice Session ▶
                </button>
              </>
            )}
          </div>
        </div>
      </div>
    )
  }

  // ── Render: Report ───────────────────────────────────────────────────────
  if (view === 'report') {
    return <SessionReport report={report} onNewSession={handleNewSession} />
  }

  // ── Render: Session ───────────────────────────────────────────────────────
  const inQA = sessionStatus === 'qa_active'

  return (
    <div style={sessionStyles.page}>
      {/* Top bar */}
      <div style={sessionStyles.topBar}>
        <div style={sessionStyles.topLeft}>
          <span style={sessionStyles.appName}>🎓 SeminarCoach</span>
          <StatusBadge status={sessionStatus} connected={connected} />
        </div>
        <div style={sessionStyles.topRight}>
          {!inQA && sessionStatus === 'presenting' && (
            <button className="btn-warn" onClick={handleTakeQuestions}>
              ❓ Take Questions
            </button>
          )}
          <button className="btn-danger" onClick={handleEndSession}>
            End Session
          </button>
        </div>
      </div>

      {/* Main grid */}
      <div style={sessionStyles.grid}>
        {/* Left — slides */}
        <div style={sessionStyles.left}>
          <SlideViewer
            slides={slides}
            currentIndex={currentSlide}
            onAdvance={handleAdvance}
            onBack={handleBack}
            disabled={inQA}
          />
        </div>

        {/* Right — video + panels */}
        <div style={sessionStyles.right}>
          <VideoCapture setVideoRef={setVideoRef} expression={expression} recording={recording} />

          {inQA ? (
            <QAMode
              question={qaQuestion}
              evaluation={qaEvaluation}
              qaComplete={qaComplete}
              onStartAnswer={handleStartAnswer}
              onAnswerDone={handleAnswerDone}
              isAnswering={isAnswering}
              answerTranscript={answerTranscript}
            />
          ) : (
            <FeedbackPanel
              feedbacks={feedbacks}
              transcript={transcript}
              slideIndex={currentSlide}
            />
          )}
        </div>
      </div>

      {error && (
        <div style={sessionStyles.errorToast} onClick={() => setError(null)}>
          ⚠ {error}
        </div>
      )}
    </div>
  )
}

function MicStatus({ state }) {
  if (state === 'granted') {
    return (
      <div style={{ fontSize: 12, padding: '6px 10px', borderRadius: 6, background: 'rgba(52,211,153,0.1)', border: '1px solid var(--accent2)', color: 'var(--accent2)' }}>
        🎤 Microphone permission granted
      </div>
    )
  }
  if (state === 'denied') {
    return (
      <div style={{ fontSize: 12, padding: '8px 12px', borderRadius: 6, background: 'rgba(248,113,113,0.1)', border: '1px solid var(--danger)', color: 'var(--danger)', lineHeight: 1.5 }}>
        <strong>🚫 Microphone blocked</strong><br />
        Open <strong>System Settings → Privacy &amp; Security → Microphone</strong>, enable your browser, then <strong>quit (⌘Q) and reopen</strong> it.
      </div>
    )
  }
  if (state === 'prompt') {
    return (
      <div style={{ fontSize: 12, padding: '6px 10px', borderRadius: 6, background: 'rgba(251,191,36,0.1)', border: '1px solid #f59e0b', color: '#d97706' }}>
        🎤 Microphone permission will be requested when you click Start
      </div>
    )
  }
  // 'unknown' — browser doesn't support permissions API (e.g. Safari)
  return null
}

function StatusBadge({ status, connected }) {
  const map = {
    idle:       { label: 'Ready',      cls: 'badge-purple' },
    presenting: { label: 'Presenting', cls: 'badge-green' },
    qa_active:  { label: 'Q&A',        cls: 'badge-orange' },
    ended:      { label: 'Ended',      cls: 'badge-red' },
  }
  const { label, cls } = map[status] ?? { label: status, cls: 'badge-purple' }
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <span className={`badge ${cls}`}>{label}</span>
      <span style={{ fontSize: 10, color: connected ? 'var(--accent2)' : 'var(--danger)' }}>
        {connected ? '● live' : '○ connecting…'}
      </span>
    </div>
  )
}

// ── Styles ────────────────────────────────────────────────────────────────

const setupStyles = {
  page: {
    minHeight: '100vh',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    padding: 20,
  },
  card: {
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 16,
    padding: 40,
    width: '100%',
    maxWidth: 440,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    gap: 12,
    boxShadow: 'var(--shadow)',
  },
  logo: { fontSize: 48 },
  title: { fontSize: 26, fontWeight: 700, letterSpacing: '-0.02em' },
  sub: { color: 'var(--text2)', fontSize: 13, textAlign: 'center', lineHeight: 1.5 },
  form: { width: '100%', display: 'flex', flexDirection: 'column', gap: 12, marginTop: 8 },
  label: { fontSize: 12, fontWeight: 600, color: 'var(--text2)' },
  sessionTag: {
    fontSize: 12, color: 'var(--text)',
    background: 'var(--surface2)', border: '1px solid var(--border)',
    borderRadius: 6, padding: '6px 10px',
    display: 'flex', alignItems: 'center', gap: 4,
  },
  uploadArea: {
    border: '2px dashed var(--border)',
    borderRadius: 8,
    padding: '20px 16px',
    textAlign: 'center',
    cursor: 'pointer',
    fontSize: 13,
    transition: 'border-color 0.2s',
  },
  error: {
    background: 'rgba(248,113,113,0.1)',
    border: '1px solid var(--danger)',
    color: 'var(--danger)',
    borderRadius: 6,
    padding: '8px 12px',
    fontSize: 12,
    width: '100%',
  },
}

const sessionStyles = {
  page: {
    display: 'flex',
    flexDirection: 'column',
    height: '100vh',
    overflow: 'hidden',
  },
  topBar: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    padding: '10px 16px',
    background: 'var(--surface)',
    borderBottom: '1px solid var(--border)',
    flexShrink: 0,
  },
  topLeft: { display: 'flex', alignItems: 'center', gap: 12 },
  topRight: { display: 'flex', gap: 8 },
  appName: { fontWeight: 700, fontSize: 15 },
  grid: {
    display: 'grid',
    gridTemplateColumns: '1fr 340px',
    gap: 12,
    padding: 12,
    flex: 1,
    minHeight: 0,
    overflow: 'hidden',
  },
  left: {
    display: 'flex',
    flexDirection: 'column',
    minHeight: 0,
    overflow: 'hidden',
  },
  right: {
    display: 'flex',
    flexDirection: 'column',
    gap: 10,
    overflowY: 'auto',
    minHeight: 0,
  },
  errorToast: {
    position: 'fixed',
    bottom: 16,
    left: '50%',
    transform: 'translateX(-50%)',
    background: 'var(--danger)',
    color: '#fff',
    padding: '8px 16px',
    borderRadius: 8,
    fontSize: 13,
    cursor: 'pointer',
    zIndex: 50,
  },
}
