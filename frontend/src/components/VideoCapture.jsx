import React, { useEffect, useRef } from 'react'

export function VideoCapture({ setVideoRef, expression, recording }) {
  const videoEl = useRef(null)

  useEffect(() => {
    if (videoEl.current) setVideoRef(videoEl.current)
  }, [setVideoRef])

  const exprColor = {
    confident: '#4ade80',
    engaged:   '#4ade80',
    happy:     '#4ade80',
    neutral:   '#9097b0',
    nervous:   '#fb923c',
    confused:  '#fb923c',
    bored:     '#f87171',
  }[expression?.dominant] ?? '#9097b0'

  return (
    <div style={styles.container}>
      <div style={styles.videoWrap}>
        <video
          ref={videoEl}
          autoPlay
          muted
          playsInline
          style={styles.video}
        />
        {recording && (
          <div style={styles.recBadge}>
            <span className="pulse" /> REC
          </div>
        )}
      </div>

      {expression && (
        <div style={styles.exprBar}>
          <span style={{ ...styles.exprDot, background: exprColor }} />
          <span style={{ fontWeight: 600, color: exprColor, textTransform: 'capitalize' }}>
            {expression.dominant}
          </span>
          {expression.eye_contact === false && (
            <span style={styles.eyeWarn}>👀 look at camera</span>
          )}
          {expression.note && (
            <span style={styles.exprNote}>{expression.note}</span>
          )}
        </div>
      )}
    </div>
  )
}

const styles = {
  container: {
    display: 'flex',
    flexDirection: 'column',
    gap: 8,
  },
  videoWrap: {
    position: 'relative',
    borderRadius: 'var(--radius)',
    overflow: 'hidden',
    background: '#000',
    aspectRatio: '4/3',
  },
  video: {
    width: '100%',
    height: '100%',
    objectFit: 'cover',
    transform: 'scaleX(-1)',  // mirror for natural feel
  },
  recBadge: {
    position: 'absolute',
    top: 8,
    left: 8,
    display: 'flex',
    alignItems: 'center',
    gap: 5,
    background: 'rgba(0,0,0,0.6)',
    color: '#f87171',
    fontSize: 11,
    fontWeight: 700,
    padding: '3px 8px',
    borderRadius: 99,
    letterSpacing: '0.05em',
  },
  exprBar: {
    display: 'flex',
    alignItems: 'center',
    gap: 8,
    background: 'var(--surface)',
    border: '1px solid var(--border)',
    borderRadius: 8,
    padding: '6px 10px',
    fontSize: 12,
    flexWrap: 'wrap',
  },
  exprDot: {
    width: 8,
    height: 8,
    borderRadius: '50%',
    flexShrink: 0,
  },
  eyeWarn: {
    color: 'var(--warn)',
    fontSize: 11,
    marginLeft: 4,
  },
  exprNote: {
    color: 'var(--text2)',
    fontSize: 11,
    flex: 1,
    minWidth: 0,
    overflow: 'hidden',
    textOverflow: 'ellipsis',
    whiteSpace: 'nowrap',
  },
}
