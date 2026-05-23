import React, { useEffect, useRef, useState, useCallback } from 'react'

const TYPE_COLOR = {
  factual:       'badge-purple',
  conceptual:    'badge-purple',
  application:   'badge-green',
  critical:      'badge-red',
  clarification: 'badge-orange',
}

export function QAMode({ question, evaluation, qaComplete, onAnswerDone, isAnswering, onStartAnswer, answerTranscript, followUpFeedback, onDismissFollowUpFeedback }) {
  const audioRef = useRef(null)
  const [audioReady, setAudioReady] = useState(false)
  const [audioPlaying, setAudioPlaying] = useState(false)
  // Track whether the user stopped recording but evaluation hasn't arrived yet
  const [processingAnswer, setProcessingAnswer] = useState(false)

  const handleAnswerDone = useCallback(() => {
    setProcessingAnswer(true)
    onAnswerDone()
  }, [onAnswerDone])

  // Auto-play question audio when a new question arrives.
  // The cleanup function stops any in-progress audio when the question changes
  // or when the component unmounts (e.g. session ended).
  useEffect(() => {
    // New question → reset processing state
    setProcessingAnswer(false)
    if (!question?.audio_url) {
      setAudioReady(false)
      return
    }
    setAudioReady(false)
    setAudioPlaying(false)
    const audio = new Audio(question.audio_url)
    audioRef.current = audio
    audio.oncanplaythrough = () => setAudioReady(true)
    audio.onplay = () => setAudioPlaying(true)
    audio.onended = () => setAudioPlaying(false)
    audio.onerror = () => setAudioReady(false)
    audio.load()
    // Auto-play after short delay
    const playTimer = setTimeout(() => audio.play().catch(() => {}), 600)

    // Cleanup: stop audio when question changes or component unmounts
    return () => {
      clearTimeout(playTimer)
      audio.pause()
      audio.src = ''
      audio.oncanplaythrough = null
      audio.onplay = null
      audio.onended = null
      audio.onerror = null
      if (audioRef.current === audio) {
        audioRef.current = null
      }
    }
  }, [question?.audio_url])

  // When evaluation arrives, clear the processing spinner
  useEffect(() => {
    if (evaluation) setProcessingAnswer(false)
  }, [evaluation])

  if (qaComplete) {
    const fu = qaComplete.follow_up_stats
    return (
      <div style={styles.complete}>
        <div style={styles.completeIcon}>✅</div>
        <p style={{ fontWeight: 600, fontSize: 15 }}>Q&amp;A Complete</p>
        <p style={{ color: 'var(--text2)', fontSize: 13 }}>
          {qaComplete.questions_count} question{qaComplete.questions_count !== 1 ? 's' : ''} ·{' '}
          avg score{' '}
          <strong style={{ color: scoreColor(qaComplete.avg_score) }}>
            {Math.round(qaComplete.avg_score * 100)}%
          </strong>
        </p>
        {fu && fu.total_follow_ups > 0 && (
          <div style={{
            marginTop: 8,
            padding: '8px 12px',
            background: fu.questions_needing_max_follow_up > 0
              ? 'rgba(251,191,36,0.1)' : 'rgba(148,163,184,0.1)',
            border: `1px solid ${fu.questions_needing_max_follow_up > 0 ? '#f59e0b' : 'var(--border)'}`,
            borderRadius: 6,
            fontSize: 12,
            color: 'var(--text)',
            textAlign: 'left',
            width: '100%',
          }}>
            <strong>Follow-up summary:</strong>{' '}
            {fu.total_follow_ups} follow-up{fu.total_follow_ups !== 1 ? 's' : ''} across{' '}
            {fu.questions_needing_follow_up} question{fu.questions_needing_follow_up !== 1 ? 's' : ''}.
            {fu.questions_needing_max_follow_up > 0 && (
              <span style={{ color: '#d97706' }}>
                {' '}{fu.questions_needing_max_follow_up} reached the max (2). Work on more complete initial answers.
              </span>
            )}
          </div>
        )}
        <p style={{ color: 'var(--text2)', fontSize: 12, marginTop: 8 }}>
          Continue presenting when ready.
        </p>
      </div>
    )
  }

  if (!question) {
    return (
      <div style={styles.waiting}>
        <div style={styles.spinner} />
        <p style={{ color: 'var(--text2)', fontSize: 13 }}>Generating questions…</p>
      </div>
    )
  }

  return (
    <div style={styles.container}>
      <div style={styles.header}>
        <span style={styles.qaLabel}>Q&amp;A Mode</span>
        <span style={{ color: 'var(--text2)', fontSize: 12 }}>
          Question {question.index + 1} of {question.total}
        </span>
      </div>

      {/* Follow-up feedback banner — dismissible */}
      {followUpFeedback && (
        <div style={styles.followUpBanner}>
          <div style={{ flex: 1 }}>
            <strong style={{ fontSize: 12 }}>⚠ Follow-up needed</strong>
            <p style={{ fontSize: 12, color: 'var(--text)', margin: '3px 0 0' }}>
              {followUpFeedback.message}
            </p>
          </div>
          <button
            onClick={onDismissFollowUpFeedback}
            style={{ background: 'none', border: 'none', cursor: 'pointer', color: 'var(--text2)', fontSize: 16, padding: 0, lineHeight: 1, flexShrink: 0 }}
          >
            ×
          </button>
        </div>
      )}

      <div style={styles.questionCard}>
        <div style={styles.qTop}>
          <span className={`badge ${TYPE_COLOR[question.type] ?? 'badge-purple'}`}>
            {question.type}
          </span>
          {audioPlaying && <span style={styles.speaking}>🔊 Speaking…</span>}
          {audioReady && !audioPlaying && (
            <button
              className="btn-secondary"
              style={{ padding: '3px 10px', fontSize: 11 }}
              onClick={() => audioRef.current?.play().catch(() => {})}
            >
              🔁 Replay
            </button>
          )}
        </div>
        <p style={styles.questionText}>{question.text}</p>
      </div>

      {/* Show "processing" spinner between Done click and evaluation arriving */}
      {processingAnswer && !evaluation && (
        <div style={styles.processingRow}>
          <div style={styles.spinner} />
          <span style={{ fontSize: 12, color: 'var(--text2)' }}>Transcribing &amp; evaluating your answer…</span>
        </div>
      )}

      {evaluation && (
        <div style={styles.evalCard}>
          <div style={styles.evalHeader}>
            <span style={{ fontWeight: 600, fontSize: 12 }}>Your Answer</span>
            <ScoreBadge score={evaluation.score} />
          </div>
          {/* Show what was transcribed from the user's speech */}
          {answerTranscript && answerTranscript !== '(no answer provided)' && (
            <p style={styles.answerText}>"{answerTranscript}"</p>
          )}
          {answerTranscript === '(no answer provided)' && (
            <p style={{ ...styles.evalFeedback, color: 'var(--danger)', marginBottom: 4 }}>
              ⚠ No answer was captured — check your microphone.
            </p>
          )}
          <p style={styles.evalFeedback}>{evaluation.feedback}</p>
          {evaluation.hint && (
            <p style={{ ...styles.evalFeedback, color: 'var(--accent)', marginTop: 4 }}>
              💡 Hint: {evaluation.hint}
            </p>
          )}
          {evaluation.follow_up && (
            <p style={{ ...styles.evalFeedback, color: 'var(--warn)', marginTop: 4 }}>
              ↪ Follow-up coming next…
            </p>
          )}
        </div>
      )}

      <div style={styles.answerControls}>
        {!isAnswering && !processingAnswer ? (
          <button className="btn-success" onClick={onStartAnswer} style={{ flex: 1 }}>
            🎤 Start Answering
          </button>
        ) : isAnswering ? (
          <button className="btn-warn" onClick={handleAnswerDone} style={{ flex: 1 }}>
            <span className="pulse" style={{ marginRight: 6 }} />
            ✓ Done Answering
          </button>
        ) : null}
      </div>
    </div>
  )
}

function ScoreBadge({ score }) {
  const pct = Math.round(score * 100)
  const color = scoreColor(score)
  return (
    <span style={{ fontSize: 13, fontWeight: 700, color }}>
      {pct}%
    </span>
  )
}

function scoreColor(score) {
  if (score >= 0.8) return '#4ade80'
  if (score >= 0.5) return '#fb923c'
  return '#f87171'
}

const styles = {
  container: {
    display: 'flex',
    flexDirection: 'column',
    gap: 12,
  },
  header: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  qaLabel: {
    fontWeight: 700,
    fontSize: 13,
    color: 'var(--accent)',
    letterSpacing: '0.05em',
    textTransform: 'uppercase',
  },
  questionCard: {
    background: 'var(--surface2)',
    border: '1px solid var(--accent)',
    borderRadius: 8,
    padding: 14,
    display: 'flex',
    flexDirection: 'column',
    gap: 10,
  },
  qTop: { display: 'flex', alignItems: 'center', gap: 8 },
  questionText: {
    fontSize: 14,
    lineHeight: 1.6,
    color: 'var(--text)',
    fontWeight: 500,
  },
  speaking: { fontSize: 11, color: 'var(--accent2)' },
  evalCard: {
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: 12,
  },
  evalHeader: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
    marginBottom: 8,
  },
  answerText: {
    fontSize: 12,
    color: 'var(--text2)',
    fontStyle: 'italic',
    lineHeight: 1.5,
    marginBottom: 8,
    padding: '6px 8px',
    background: 'var(--surface2)',
    borderRadius: 6,
    borderLeft: '3px solid var(--accent)',
  },
  evalFeedback: { fontSize: 12, color: 'var(--text)', lineHeight: 1.5 },
  answerControls: { display: 'flex', gap: 8 },
  processingRow: {
    display: 'flex',
    alignItems: 'center',
    gap: 10,
    padding: '10px 12px',
    background: 'var(--surface)',
    borderRadius: 8,
    border: '1px solid var(--border)',
  },
  waiting: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 10,
    padding: 24,
    background: 'var(--surface)',
    borderRadius: 8,
    border: '1px solid var(--border)',
  },
  spinner: {
    width: 16,
    height: 16,
    border: '2px solid var(--border)',
    borderTopColor: 'var(--accent)',
    borderRadius: '50%',
    animation: 'spin 0.8s linear infinite',
  },
  complete: {
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    gap: 8,
    padding: 24,
    background: 'var(--surface)',
    borderRadius: 8,
    border: '1px solid var(--border)',
    textAlign: 'center',
  },
  completeIcon: { fontSize: 32 },
  followUpBanner: {
    display: 'flex',
    alignItems: 'flex-start',
    gap: 10,
    padding: '10px 12px',
    background: 'rgba(251,191,36,0.1)',
    border: '1px solid #f59e0b',
    borderRadius: 8,
    color: '#d97706',
    lineHeight: 1.4,
  },
}
