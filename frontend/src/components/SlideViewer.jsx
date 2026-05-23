import React from 'react'

export function SlideViewer({ slides, currentIndex, onAdvance, onBack, disabled }) {
  const slide = slides?.[currentIndex]
  const total = slides?.length ?? 0

  if (!slides || total === 0) {
    return (
      <div style={styles.empty}>
        <div style={styles.emptyIcon}>📄</div>
        <p style={{ color: 'var(--text2)', marginTop: 8 }}>No slides loaded</p>
      </div>
    )
  }

  return (
    <div style={styles.container}>
      <div style={styles.imageWrap}>
        <img
          key={slide.image_url}
          src={slide.image_url}
          alt={`Slide ${currentIndex + 1}`}
          style={styles.image}
        />
        <div style={styles.slideNum}>{currentIndex + 1} / {total}</div>
      </div>

      <div style={styles.controls}>
        <button
          className="btn-secondary"
          onClick={onBack}
          disabled={disabled || currentIndex === 0}
        >
          ← Prev
        </button>

        <div style={styles.dots}>
          {slides.map((_, i) => (
            <div
              key={i}
              style={{
                ...styles.dot,
                background: i === currentIndex ? 'var(--accent)' : 'var(--border)',
                transform: i === currentIndex ? 'scale(1.3)' : 'scale(1)',
              }}
            />
          ))}
        </div>

        <button
          className="btn-secondary"
          onClick={onAdvance}
          disabled={disabled || currentIndex === total - 1}
        >
          Next →
        </button>
      </div>
    </div>
  )
}

const styles = {
  container: {
    display: 'flex',
    flexDirection: 'column',
    gap: 12,
    height: '100%',
  },
  imageWrap: {
    position: 'relative',
    flex: 1,
    borderRadius: 'var(--radius)',
    overflow: 'hidden',
    background: '#000',
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'center',
    minHeight: 0,
  },
  image: {
    maxWidth: '100%',
    maxHeight: '100%',
    objectFit: 'contain',
  },
  slideNum: {
    position: 'absolute',
    bottom: 8,
    right: 10,
    background: 'rgba(0,0,0,0.6)',
    color: '#fff',
    fontSize: 12,
    padding: '2px 8px',
    borderRadius: 99,
  },
  controls: {
    display: 'flex',
    alignItems: 'center',
    justifyContent: 'space-between',
    gap: 8,
    padding: '0 4px',
  },
  dots: {
    display: 'flex',
    gap: 5,
    flexWrap: 'wrap',
    justifyContent: 'center',
    flex: 1,
  },
  dot: {
    width: 7,
    height: 7,
    borderRadius: '50%',
    transition: 'all 0.2s',
  },
  empty: {
    flex: 1,
    display: 'flex',
    flexDirection: 'column',
    alignItems: 'center',
    justifyContent: 'center',
    background: 'var(--surface)',
    borderRadius: 'var(--radius)',
    border: '1px solid var(--border)',
  },
  emptyIcon: { fontSize: 40 },
}
