import React from 'react'

const GRADE_COLOR = { A: '#4ade80', B: '#a3e635', C: '#fb923c', D: '#f97316', F: '#f87171' }

export function SessionReport({ report, onNewSession }) {
  if (!report) return null

  const gradeColor = GRADE_COLOR[report.overall_grade] ?? '#9097b0'

  return (
    <div style={styles.overlay}>
      <div style={styles.modal}>
        <div style={styles.header}>
          <div>
            <h2 style={styles.title}>Session Complete</h2>
            <p style={{ color: 'var(--text2)', fontSize: 13 }}>
              {report.total_duration_minutes?.toFixed(1)} min ·{' '}
              {report.slide_scores?.length ?? 0} slides covered
            </p>
          </div>
          <div style={{ ...styles.grade, color: gradeColor, borderColor: gradeColor }}>
            {report.overall_grade}
          </div>
        </div>

        <div style={styles.scoreRow}>
          <ScoreCard label="Delivery" score={report.delivery_score} />
          <ScoreCard label="Content" score={report.content_score} />
          <ScoreCard label="Q&A" score={report.qa_score} empty={!report.qa_scores?.length} />
        </div>

        {report.top_recommendations?.length > 0 && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>Top Recommendations</h3>
            <ul style={styles.recList}>
              {report.top_recommendations.map((r, i) => (
                <li key={i} style={styles.recItem}>
                  <span style={styles.recNum}>{i + 1}</span>
                  <span>{r}</span>
                </li>
              ))}
            </ul>
          </div>
        )}

        {report.slide_scores?.length > 0 && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>Per-Slide Breakdown</h3>
            <div style={styles.slideList}>
              {report.slide_scores.map((s) => (
                <div key={s.slide_index} style={styles.slideRow}>
                  <span style={styles.slideLabel}>Slide {s.slide_index + 1}</span>
                  <span style={{ color: 'var(--text2)', fontSize: 11 }}>
                    {s.pace_wpm > 0 ? `${Math.round(s.pace_wpm)}wpm` : '—'}
                  </span>
                  <span style={{ color: 'var(--text2)', fontSize: 11 }}>
                    {s.filler_count} fillers
                  </span>
                  <CoverageBar score={s.coverage_score} />
                  {s.feedback && <p style={styles.slideFb}>{s.feedback}</p>}
                </div>
              ))}
            </div>
          </div>
        )}

        {report.qa_scores?.length > 0 && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>Q&A Breakdown</h3>
            {report.qa_scores.map((q, i) => (
              <div key={i} style={styles.qaRow}>
                <div style={styles.qaRowTop}>
                  <span style={styles.qaQ}>{q.question}</span>
                  <span style={{ color: scoreColor(q.score), fontWeight: 700, fontSize: 13, flexShrink: 0 }}>
                    {Math.round(q.score * 100)}%
                  </span>
                </div>
                {q.feedback && <p style={styles.qaFb}>{q.feedback}</p>}
              </div>
            ))}
          </div>
        )}

        <button className="btn-primary" onClick={onNewSession} style={{ width: '100%', marginTop: 8, padding: '11px 0' }}>
          Start New Session
        </button>
      </div>
    </div>
  )
}

function ScoreCard({ label, score, empty }) {
  const pct = Math.round((score ?? 0) * 100)
  const color = empty ? 'var(--text2)' : scoreColor(score)
  return (
    <div style={styles.scoreCard}>
      <div style={{ fontSize: 22, fontWeight: 700, color }}>
        {empty ? '—' : `${pct}%`}
      </div>
      <div style={{ fontSize: 11, color: 'var(--text2)', marginTop: 2 }}>{label}</div>
    </div>
  )
}

function CoverageBar({ score }) {
  const pct = Math.round((score ?? 0) * 100)
  const color = pct >= 80 ? '#4ade80' : pct >= 50 ? '#fb923c' : '#f87171'
  return (
    <div style={{ display: 'flex', alignItems: 'center', gap: 5 }}>
      <div style={{ width: 50, height: 4, background: 'var(--border)', borderRadius: 99, overflow: 'hidden' }}>
        <div style={{ width: `${pct}%`, height: '100%', background: color, borderRadius: 99 }} />
      </div>
      <span style={{ fontSize: 10, color }}>{pct}%</span>
    </div>
  )
}

function scoreColor(score) {
  if (score >= 0.8) return '#4ade80'
  if (score >= 0.5) return '#fb923c'
  return '#f87171'
}

const styles = {
  overlay: {
    position: 'fixed',
    inset: 0,
    background: 'rgba(0,0,0,0.7)',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    zIndex: 100,
    padding: 20,
  },
  modal: {
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 14,
    padding: 24,
    maxWidth: 640,
    width: '100%',
    maxHeight: '90vh',
    overflowY: 'auto',
    display: 'flex',
    flexDirection: 'column',
    gap: 16,
    boxShadow: 'var(--shadow)',
  },
  header: { display: 'flex', justifyContent: 'space-between', alignItems: 'flex-start' },
  title: { fontSize: 20, fontWeight: 700, marginBottom: 4 },
  grade: {
    width: 64,
    height: 64,
    border: '3px solid',
    borderRadius: '50%',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    fontSize: 26,
    fontWeight: 800,
    flexShrink: 0,
  },
  scoreRow: { display: 'flex', gap: 12 },
  scoreCard: {
    flex: 1,
    background: 'var(--surface2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '12px 0',
    textAlign: 'center',
  },
  section: { display: 'flex', flexDirection: 'column', gap: 10 },
  sectionTitle: { fontSize: 13, fontWeight: 600, color: 'var(--text2)', textTransform: 'uppercase', letterSpacing: '0.05em' },
  recList: { listStyle: 'none', display: 'flex', flexDirection: 'column', gap: 8 },
  recItem: { display: 'flex', gap: 10, alignItems: 'flex-start', fontSize: 13 },
  recNum: {
    width: 20, height: 20, borderRadius: '50%',
    background: 'var(--accent)', color: '#fff',
    display: 'flex', alignItems: 'center', justifyContent: 'center',
    fontSize: 11, fontWeight: 700, flexShrink: 0,
  },
  slideList: { display: 'flex', flexDirection: 'column', gap: 8 },
  slideRow: {
    background: 'var(--surface2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '8px 12px',
    display: 'flex',
    alignItems: 'center',
    gap: 12,
    flexWrap: 'wrap',
  },
  slideLabel: { fontWeight: 600, fontSize: 12, minWidth: 50 },
  slideFb: { width: '100%', fontSize: 11, color: 'var(--text2)', marginTop: 2 },
  qaRow: {
    background: 'var(--surface2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '8px 12px',
  },
  qaRowTop: { display: 'flex', gap: 10, alignItems: 'flex-start', justifyContent: 'space-between' },
  qaQ: { fontSize: 12, color: 'var(--text)', flex: 1 },
  qaFb: { fontSize: 11, color: 'var(--text2)', marginTop: 4 },
}
