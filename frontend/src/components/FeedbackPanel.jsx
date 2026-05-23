import React from 'react'

export function FeedbackPanel({ feedbacks, transcript, slideIndex }) {
  const latest = feedbacks?.[feedbacks.length - 1]

  const paceColor = (wpm) => {
    if (wpm === 0) return 'var(--text2)'
    if (wpm < 110 || wpm > 180) return '#f87171'
    if (wpm < 120 || wpm > 160) return '#fb923c'
    return '#4ade80'
  }

  return (
    <div style={styles.container}>
      <div style={styles.header}>
        <span style={styles.title}>Live Transcript</span>
        {transcript && <span style={styles.wordCount}>{transcript.split(' ').filter(Boolean).length} words</span>}
      </div>

      <div style={styles.transcript}>
        {transcript
          ? <p style={styles.transcriptText}>{transcript}</p>
          : <p style={styles.placeholder}>Transcript will appear here as you speak…</p>
        }
      </div>

      {latest && (
        <div style={styles.feedbackCard}>
          <div style={styles.fbHeader}>
            <span style={styles.fbTitle}>Slide {(latest.slide_index ?? 0) + 1} Feedback</span>
            <CoverageBar score={latest.coverage_score} />
          </div>

          <div style={styles.metricsRow}>
            <Metric
              label="Pace"
              value={latest.pace_wpm > 0 ? `${Math.round(latest.pace_wpm)} wpm` : '—'}
              color={paceColor(latest.pace_wpm)}
              hint="ideal: 120–160"
            />
            <Metric
              label="Fillers"
              value={latest.filler_count}
              color={latest.filler_count > 5 ? '#f87171' : latest.filler_count > 2 ? '#fb923c' : '#4ade80'}
            />
            <Metric
              label="Coverage"
              value={latest.coverage_score > 0 ? `${Math.round(latest.coverage_score * 100)}%` : '—'}
              color={latest.coverage_score >= 0.8 ? '#4ade80' : latest.coverage_score >= 0.5 ? '#fb923c' : '#f87171'}
            />
          </div>

          {latest.filler_words?.length > 0 && (
            <div style={styles.fillerRow}>
              {latest.filler_words.map(w => (
                <span key={w} className="badge badge-orange">{w}</span>
              ))}
            </div>
          )}

          {latest.expression_summary?.dominant && (
            <div style={styles.expressionRow}>
              <span style={styles.label}>Expression</span>
              <span style={{ textTransform: 'capitalize', color: 'var(--text)' }}>
                {latest.expression_summary.dominant}
              </span>
              {latest.expression_summary.eye_contact_pct !== undefined && (
                <span style={{ color: 'var(--text2)', fontSize: 11 }}>
                  · eye contact {latest.expression_summary.eye_contact_pct}%
                </span>
              )}
            </div>
          )}

          {/* Guidelines check indicators — shown only when backend provides them */}
          {(latest.so_what_present !== null && latest.so_what_present !== undefined) && (
            <div style={styles.guidelinesRow}>
              <GuidelinePill label='"So What?"' ok={latest.so_what_present} />
              <GuidelinePill label="Connector" ok={latest.verbal_connector_present} />
              <GuidelinePill label="Engagement" ok={latest.audience_engagement_present} />
              <GuidelinePill label="Story" ok={latest.storytelling_present} />
              {latest.simplicity_score !== null && latest.simplicity_score !== undefined && (
                <span style={{ fontSize: 10, color: 'var(--text2)', marginLeft: 2 }}>
                  simplicity {Math.round(latest.simplicity_score * 100)}%
                </span>
              )}
            </div>
          )}

          {latest.coverage_note && (
            <p style={styles.note}><strong>Coverage:</strong> {latest.coverage_note}</p>
          )}
          {latest.delivery_note && (
            <p style={styles.note}><strong>Delivery:</strong> {latest.delivery_note}</p>
          )}
          {latest.overall && (
            <p style={{ ...styles.note, color: 'var(--accent)', fontWeight: 500 }}>
              💡 {latest.overall}
            </p>
          )}
        </div>
      )}

      {feedbacks?.length === 0 && (
        <div style={styles.emptyFb}>
          <p style={{ color: 'var(--text2)', fontSize: 12 }}>
            Feedback cards will appear after each slide.
          </p>
        </div>
      )}
    </div>
  )
}

function GuidelinePill({ label, ok }) {
  if (ok === null || ok === undefined) return null
  return (
    <span style={{
      fontSize: 10,
      padding: '2px 7px',
      borderRadius: 99,
      background: ok ? 'rgba(74,222,128,0.12)' : 'rgba(248,113,113,0.12)',
      border: `1px solid ${ok ? '#4ade80' : '#f87171'}`,
      color: ok ? '#4ade80' : '#f87171',
      whiteSpace: 'nowrap',
    }}>
      {ok ? '✓' : '✗'} {label}
    </span>
  )
}

function Metric({ label, value, color, hint }) {
  return (
    <div style={{ textAlign: 'center' }}>
      <div style={{ fontSize: 18, fontWeight: 700, color }}>{value}</div>
      <div style={{ fontSize: 10, color: 'var(--text2)', marginTop: 2 }}>{label}</div>
      {hint && <div style={{ fontSize: 9, color: 'var(--border)', marginTop: 1 }}>{hint}</div>}
    </div>
  )
}

function CoverageBar({ score }) {
  const pct = Math.round((score ?? 0) * 100)
  const color = pct >= 80 ? '#4ade80' : pct >= 50 ? '#fb923c' : '#f87171'
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 6 }}>
      <div style={{ width: 60, height: 5, background: 'var(--border)', borderRadius: 99, overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', background: color, borderRadius: 99, transition: 'width 0.4s' }} />
      </div>
      <span style={{ fontSize: 11, color }}>{pct}%</span>
    </div>
  )
}

const styles = {
  container: {
    display: 'flex',
    flexDirection: 'column',
    gap: 10,
    height: '100%',
    overflow: 'hidden',
  },
  header: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  title: { fontWeight: 600, fontSize: 13 },
  wordCount: { fontSize: 11, color: 'var(--text2)' },
  transcript: {
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: 10,
    minHeight: 60,
    maxHeight: 100,
    overflowY: 'auto',
  },
  transcriptText: { fontSize: 12, color: 'var(--text)', lineHeight: 1.6 },
  placeholder: { fontSize: 12, color: 'var(--text2)', fontStyle: 'italic' },
  feedbackCard: {
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: 12,
    display: 'flex',
    flexDirection: 'column',
    gap: 10,
    flex: 1,
    overflow: 'auto',
  },
  fbHeader: {
    display: 'flex',
    justifyContent: 'space-between',
    alignItems: 'center',
  },
  fbTitle: { fontWeight: 600, fontSize: 12 },
  metricsRow: {
    display: 'flex',
    justifyContent: 'space-around',
    padding: '8px 0',
    borderTop: '1px solid var(--border)',
    borderBottom: '1px solid var(--border)',
  },
  fillerRow: { display: 'flex', gap: 4, flexWrap: 'wrap' },
  guidelinesRow: { display: 'flex', gap: 5, flexWrap: 'wrap', alignItems: 'center' },
  expressionRow: {
    display: 'flex',
    alignItems: 'center',
    gap: 8,
    fontSize: 12,
  },
  label: { color: 'var(--text2)', fontSize: 11 },
  note: { fontSize: 12, color: 'var(--text)', lineHeight: 1.5 },
  emptyFb: {
    flex: 1,
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: 16,
  },
}
