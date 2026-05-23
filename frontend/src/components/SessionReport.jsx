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
              {report.total_slides > 0
                ? `${report.slides_presented ?? report.slide_scores?.length ?? 0} of ${report.total_slides} slides`
                : `${report.slide_scores?.length ?? 0} slides`}
            </p>
          </div>
          {/* Grade circle + overall score */}
          <div style={{ display: 'flex', flexDirection: 'column', alignItems: 'center', gap: 4 }}>
            <div style={{ ...styles.grade, color: gradeColor, borderColor: gradeColor }}>
              {report.overall_grade}
            </div>
            {report.overall_score !== undefined && (
              <span style={{ fontSize: 11, fontWeight: 700, color: gradeColor }}>
                {Math.round(report.overall_score * 100)}%
              </span>
            )}
          </div>
        </div>

        <div style={styles.scoreRow}>
          <ScoreCard label="Delivery" score={report.delivery_score} />
          <ScoreCard label="Content" score={report.content_score} />
          <ScoreCard label="Q&A" score={report.qa_score} empty={!report.qa_scores?.length} />
        </div>

        {/* Slide coverage warning when presenter didn't finish the deck */}
        {report.total_slides > 0 && (report.slides_presented ?? 0) < report.total_slides && (
          <div style={styles.coverageWarning}>
            <span style={{ fontWeight: 600 }}>⚠ Incomplete deck:</span>{' '}
            {report.slides_presented} of {report.total_slides} slides presented (
            {Math.round((report.slides_presented / report.total_slides) * 100)}% coverage).
            {' '}Delivery and content scores include a coverage penalty.
          </div>
        )}

        {report.top_recommendations?.length > 0 && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>
              Recommendations
              <span style={{ fontWeight: 400, color: 'var(--text2)', marginLeft: 6, textTransform: 'none', letterSpacing: 0 }}>
                — {report.top_recommendations.length} area{report.top_recommendations.length !== 1 ? 's' : ''} to improve
              </span>
            </h3>
            <ul style={styles.recList}>
              {report.top_recommendations.map((r, i) => {
                // Recommendations are formatted "DimensionName — specific advice"
                // Bold the dimension name part for quick scanning
                const dashIdx = r.indexOf(' — ')
                const dimPart = dashIdx > -1 ? r.slice(0, dashIdx) : null
                const bodyPart = dashIdx > -1 ? r.slice(dashIdx + 3) : r
                return (
                  <li key={i} style={styles.recItem}>
                    <span style={styles.recNum}>{i + 1}</span>
                    <span>
                      {dimPart && (
                        <strong style={{ color: 'var(--accent)', marginRight: 4 }}>{dimPart} —</strong>
                      )}
                      {bodyPart}
                    </span>
                  </li>
                )
              })}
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
                  <span style={{
                    color: s.filler_count > 5 ? '#f87171' : s.filler_count > 2 ? '#fb923c' : 'var(--text2)',
                    fontSize: 11,
                  }}>
                    {s.filler_count} filler{s.filler_count !== 1 ? 's' : ''}
                  </span>
                  <CoverageBar score={s.coverage_score} />
                  {/* Filler word tags */}
                  {s.filler_words?.length > 0 && (
                    <div style={styles.slideFillers}>
                      {s.filler_words.map(w => (
                        <span key={w} style={styles.fillerTag}>{w}</span>
                      ))}
                    </div>
                  )}
                  {s.feedback && <p style={styles.slideFb}>{s.feedback}</p>}
                </div>
              ))}
            </div>
          </div>
        )}

        {report.audience_profile && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>Session Context</h3>
            <div style={styles.audienceRow}>
              <span style={styles.audienceChip}>👥 {report.audience_profile.audience_type}</span>
              <span style={styles.audienceChip}>📊 {report.audience_profile.technical_level}</span>
              {report.audience_profile.context && (
                <span style={{ ...styles.audienceChip, color: 'var(--text2)', background: 'var(--surface2)' }}>
                  {report.audience_profile.context}
                </span>
              )}
            </div>
          </div>
        )}

        {report.qa_scores?.length > 0 && (
          <div style={styles.section}>
            <h3 style={styles.sectionTitle}>Q&amp;A Breakdown</h3>

            {report.follow_up_stats?.total_follow_ups > 0 && (
              <div style={{
                padding: '8px 12px',
                borderRadius: 6,
                background: report.follow_up_stats.questions_needing_max_follow_up > 0
                  ? 'rgba(251,191,36,0.1)' : 'rgba(148,163,184,0.08)',
                border: `1px solid ${report.follow_up_stats.questions_needing_max_follow_up > 0 ? '#f59e0b' : 'var(--border)'}`,
                fontSize: 12,
                color: 'var(--text)',
                marginBottom: 4,
              }}>
                <strong>Follow-up analysis:</strong>{' '}
                {report.follow_up_stats.total_follow_ups} follow-up{report.follow_up_stats.total_follow_ups !== 1 ? 's' : ''} needed
                across {report.follow_up_stats.questions_needing_follow_up} question{report.follow_up_stats.questions_needing_follow_up !== 1 ? 's' : ''}.
                {report.follow_up_stats.questions_needing_max_follow_up > 0 && (
                  <span style={{ color: '#d97706' }}>
                    {' '}{report.follow_up_stats.questions_needing_max_follow_up} reached the 2-follow-up limit.
                    Focus on giving more comprehensive initial answers.
                  </span>
                )}
              </div>
            )}

            {report.qa_scores.map((q, i) => (
              <div key={i} style={{
                ...styles.qaRow,
                ...(q.is_follow_up ? styles.qaRowFollowUp : {}),
              }}>
                <div style={styles.qaRowTop}>
                  <div style={{ flex: 1, minWidth: 0 }}>
                    {q.is_follow_up && (
                      <span style={styles.followUpLabel}>↪ Follow-up</span>
                    )}
                    <span style={styles.qaQ}>{q.question}</span>
                  </div>
                  <div style={{ display: 'flex', alignItems: 'center', gap: 8, flexShrink: 0 }}>
                    {!q.is_follow_up && q.follow_up_count > 0 && (
                      <span style={{ fontSize: 10, color: q.follow_up_count >= 2 ? '#d97706' : 'var(--text2)' }}>
                        ↪{q.follow_up_count}×
                      </span>
                    )}
                    <span style={{ color: scoreColor(q.score), fontWeight: 700, fontSize: 13 }}>
                      {Math.round(q.score * 100)}%
                    </span>
                  </div>
                </div>
                {q.feedback && <p style={styles.qaFb}>{q.feedback}</p>}
              </div>
            ))}
          </div>
        )}

        {report.dimension_scores && <DimensionScoresPanel scores={report.dimension_scores} />}

        <button className="btn-primary" onClick={onNewSession} style={{ width: '100%', marginTop: 8, padding: '11px 0' }}>
          Start New Session
        </button>
      </div>
    </div>
  )
}

const DIMENSION_GROUPS = [
  {
    label: 'Technical',
    color: '#818cf8',
    keys: [
      { key: 'clarity',    label: 'Clarity' },
      { key: 'pace_flow',  label: 'Pace & Flow' },
      { key: 'vocabulary', label: 'Vocabulary' },
      { key: 'simplicity', label: 'Simplicity' },
    ],
  },
  {
    label: 'Presence',
    color: '#34d399',
    keys: [
      { key: 'energy',          label: 'Energy' },
      { key: 'confidence',      label: 'Confidence' },
      { key: 'body_language',   label: 'Body Language' },
      { key: 'professionalism', label: 'Professionalism' },
    ],
  },
  {
    label: 'Engagement',
    color: '#fb923c',
    keys: [
      { key: 'interaction_ability', label: 'Interaction' },
      { key: 'use_of_pauses',       label: 'Pauses' },
      { key: 'qa_handling',         label: 'Q&A Handling' },
    ],
  },
]

function DimensionScoresPanel({ scores }) {
  return (
    <div style={styles.section}>
      <h3 style={styles.sectionTitle}>Evaluation Dimensions</h3>
      <div style={{ display: 'flex', flexDirection: 'column', gap: 14 }}>
        {DIMENSION_GROUPS.map(group => (
          <div key={group.label}>
            <div style={{ fontSize: 11, fontWeight: 600, color: group.color, marginBottom: 7, letterSpacing: '0.05em' }}>
              {group.label.toUpperCase()}
            </div>
            <div style={{ display: 'flex', flexDirection: 'column', gap: 5 }}>
              {group.keys.map(({ key, label }) => {
                const val = scores[key] ?? 0
                const pct = Math.round(val * 100)
                const barColor = pct >= 80 ? '#4ade80' : pct >= 55 ? '#fb923c' : '#f87171'
                return (
                  <div key={key} style={{ display: 'flex', alignItems: 'center', gap: 8 }}>
                    <span style={{ fontSize: 11, color: 'var(--text2)', width: 100, flexShrink: 0 }}>{label}</span>
                    <div style={{ flex: 1, height: 5, background: 'var(--border)', borderRadius: 99, overflow: 'hidden' }}>
                      <div style={{ width: `${pct}%`, height: '100%', background: barColor, borderRadius: 99, transition: 'width 0.5s' }} />
                    </div>
                    <span style={{ fontSize: 11, fontWeight: 600, color: barColor, width: 32, textAlign: 'right', flexShrink: 0 }}>
                      {pct}%
                    </span>
                  </div>
                )
              })}
            </div>
          </div>
        ))}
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
  coverageWarning: {
    padding: '8px 12px',
    borderRadius: 6,
    background: 'rgba(251,191,36,0.1)',
    border: '1px solid #f59e0b',
    fontSize: 12,
    color: '#d97706',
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
  slideFillers: { display: 'flex', gap: 4, flexWrap: 'wrap', width: '100%', marginTop: 2 },
  fillerTag: {
    fontSize: 10,
    padding: '1px 6px',
    borderRadius: 99,
    background: 'rgba(251,146,60,0.15)',
    border: '1px solid #fb923c',
    color: '#fb923c',
  },
  slideFb: { width: '100%', fontSize: 11, color: 'var(--text2)', marginTop: 2 },
  qaRow: {
    background: 'var(--surface2)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '8px 12px',
  },
  qaRowFollowUp: {
    marginLeft: 16,
    background: 'transparent',
    borderStyle: 'dashed',
    borderColor: 'var(--border)',
    opacity: 0.85,
  },
  followUpLabel: {
    display: 'block',
    fontSize: 9,
    fontWeight: 600,
    color: 'var(--accent)',
    textTransform: 'uppercase',
    letterSpacing: '0.06em',
    marginBottom: 2,
  },
  qaRowTop: { display: 'flex', gap: 10, alignItems: 'flex-start', justifyContent: 'space-between' },
  qaQ: { fontSize: 12, color: 'var(--text)' },
  qaFb: { fontSize: 11, color: 'var(--text2)', marginTop: 4 },
  audienceRow: { display: 'flex', flexWrap: 'wrap', gap: 6 },
  audienceChip: {
    fontSize: 11,
    padding: '3px 10px',
    borderRadius: 99,
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    color: 'var(--text)',
  },
}
