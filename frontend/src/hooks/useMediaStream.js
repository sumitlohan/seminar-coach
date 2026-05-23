import { useRef, useCallback, useState, useEffect } from 'react'

// Safe base64 encoder — avoids call-stack overflow from spread on large ArrayBuffers
// (the first WebM chunk includes the container header and can be 100–200 KB)
function arrayBufferToBase64(buffer) {
  let binary = ''
  const bytes = new Uint8Array(buffer)
  const len = bytes.byteLength
  for (let i = 0; i < len; i++) {
    binary += String.fromCharCode(bytes[i])
  }
  return btoa(binary)
}

// ── Microphone permission probe ───────────────────────────────────────────────
// Returns 'granted' | 'denied' | 'prompt' | 'unknown'
export async function probeMicPermission() {
  try {
    if (navigator.permissions) {
      const result = await navigator.permissions.query({ name: 'microphone' })
      return result.state   // 'granted' | 'denied' | 'prompt'
    }
  } catch (_) { /* Safari doesn't support permissions.query for mic */ }
  return 'unknown'
}

export function useMicPermission() {
  const [micState, setMicState] = useState('unknown')   // 'granted'|'denied'|'prompt'|'unknown'

  useEffect(() => {
    let permissionStatus = null

    async function check() {
      try {
        if (navigator.permissions) {
          permissionStatus = await navigator.permissions.query({ name: 'microphone' })
          setMicState(permissionStatus.state)
          permissionStatus.onchange = () => setMicState(permissionStatus.state)
        }
      } catch (_) {
        setMicState('unknown')
      }
    }
    check()

    return () => {
      if (permissionStatus) permissionStatus.onchange = null
    }
  }, [])

  return micState
}

// ── MediaRecorder helpers ─────────────────────────────────────────────────────

// Try to create and immediately start a MediaRecorder.
// Returns { recorder, mimeType } or throws.
function tryStartRecorder(stream, mimeType) {
  const opts = mimeType ? { mimeType } : {}
  const r = new MediaRecorder(stream, opts)
  r.start(2000)   // 2-second timeslice — throws on OS-level mic block
  return { recorder: r, mimeType: r.mimeType || mimeType || '' }
}

// Ordered list of MIME types to try. null = let the browser choose (most compatible).
const MIME_CANDIDATES = [
  null,                          // browser default — try this first, fewest restrictions
  'audio/webm',
  'audio/webm;codecs=opus',
  'audio/ogg;codecs=opus',
  'audio/mp4',
]

// ── Main hook ─────────────────────────────────────────────────────────────────
export function useMediaStream(sessionId, send) {
  const streamRef       = useRef(null)
  const videoRef        = useRef(null)
  const recorderRef     = useRef(null)
  const answerRecorderRef = useRef(null)
  const frameIntervalRef  = useRef(null)
  const canvasRef       = useRef(document.createElement('canvas'))
  const [recording, setRecording] = useState(false)
  const mimeTypeRef     = useRef('')

  const setVideoRef = useCallback((el) => {
    videoRef.current = el
    // If the stream is already running when the video element mounts
    // (happens because startMedia() now runs before setView('session')),
    // attach it immediately so the camera feed appears straight away.
    if (el && streamRef.current) {
      el.srcObject = streamRef.current
      console.log('[SeminarCoach] Video element mounted — attached existing stream')
    }
  }, [])

  const start = useCallback(async () => {
    // ── 1. Acquire media stream ─────────────────────────────────────────────
    // Try video+audio; gracefully degrade to audio-only if camera is denied.
    // On macOS, camera and microphone are SEPARATE OS-level permissions — a
    // denied camera would otherwise kill the whole session silently.
    let stream
    try {
      stream = await navigator.mediaDevices.getUserMedia({ video: true, audio: true })
      console.log('[SeminarCoach] Got video+audio stream')
    } catch (videoErr) {
      console.warn('[SeminarCoach] video+audio failed (' + videoErr.message + '), trying audio-only')
      try {
        stream = await navigator.mediaDevices.getUserMedia({ audio: true })
        console.log('[SeminarCoach] Got audio-only stream')
      } catch (audioErr) {
        console.error('[SeminarCoach] audio-only also failed:', audioErr)
        throw audioErr
      }
    }

    streamRef.current = stream
    if (videoRef.current) videoRef.current.srcObject = stream

    // ── 2. Diagnose audio tracks ────────────────────────────────────────────
    const audioTracks = stream.getAudioTracks()
    console.log('[SeminarCoach] Audio tracks:', audioTracks.length,
      audioTracks.map(t => `"${t.label}" readyState=${t.readyState} muted=${t.muted}`))

    if (audioTracks.length === 0) {
      stream.getTracks().forEach(t => t.stop())
      streamRef.current = null
      throw new Error('No microphone detected. Check System Settings → Privacy & Security → Microphone.')
    }

    // ── 3. Create and start MediaRecorder ──────────────────────────────────
    // Try each MIME option in order; stop at the first one that works.
    // Starting WITHOUT a MIME type (browser default) is tried first because
    // it bypasses a class of Chrome/macOS codec-initialisation bugs where
    // isTypeSupported() returns true but start() still throws.
    let recorder = null
    let effectiveMime = ''
    let lastErr = null

    for (const mime of MIME_CANDIDATES) {
      if (mime !== null && !MediaRecorder.isTypeSupported(mime)) continue
      try {
        const result = tryStartRecorder(stream, mime)
        recorder = result.recorder
        effectiveMime = result.mimeType
        console.log('[SeminarCoach] MediaRecorder started, effective mime:', effectiveMime || '(browser default)')
        break
      } catch (err) {
        console.warn('[SeminarCoach] recorder.start() failed for mime=' + (mime || 'default') + ':', err.message)
        lastErr = err
        recorder = null
      }
    }

    if (!recorder) {
      // Every format failed — almost always means macOS system-level mic block.
      stream.getTracks().forEach(t => t.stop())
      streamRef.current = null
      const isMac = /Mac|Macintosh/.test(navigator.userAgent)
      throw new Error(
        isMac
          ? 'Microphone blocked. Open System Settings → Privacy & Security → Microphone, ' +
            'enable your browser (Google Chrome / Safari / Firefox), ' +
            'then quit the browser completely (⌘Q) and reopen it.'
          : 'Could not start audio recording: ' + (lastErr?.message ?? 'unknown error')
      )
    }

    mimeTypeRef.current = effectiveMime
    recorderRef.current = recorder

    // ── 4. Wire up chunk handler ────────────────────────────────────────────
    let chunkCount = 0
    recorder.ondataavailable = async (e) => {
      if (e.data.size === 0) {
        console.warn('[SeminarCoach] empty chunk — mic may be muted at OS level')
        return
      }
      chunkCount++
      console.log(`[SeminarCoach] audio_chunk #${chunkCount}: ${e.data.size} bytes`)
      try {
        const buf = await e.data.arrayBuffer()
        const b64 = arrayBufferToBase64(buf)
        send({ type: 'audio_chunk', session_id: sessionId, data: b64, mime_type: effectiveMime })
      } catch (err) {
        console.error('[SeminarCoach] audio_chunk encode error:', err)
      }
    }

    recorder.onerror = (e) => console.error('[SeminarCoach] MediaRecorder error:', e.error)

    // ── 5. Video frame capture every 5 s ────────────────────────────────────
    frameIntervalRef.current = setInterval(() => {
      _captureFrame(stream, canvasRef.current, (b64) =>
        send({ type: 'video_frame', session_id: sessionId, data: b64 })
      )
    }, 5000)

    setRecording(true)
  }, [sessionId, send])

  const stop = useCallback(() => {
    recorderRef.current?.stop()
    clearInterval(frameIntervalRef.current)
    streamRef.current?.getTracks().forEach(t => t.stop())
    streamRef.current = null
    setRecording(false)
  }, [])

  // ── Q&A answer recording ──────────────────────────────────────────────────
  const startAnswerRecording = useCallback(() => {
    if (!streamRef.current) return
    // Answer recorder is always a fresh MediaRecorder — its first chunk will
    // contain the EBML/MP4 init segment, so no header-prepend is needed for Q&A.
    const mime = mimeTypeRef.current
    let ar
    try {
      ar = new MediaRecorder(streamRef.current, mime ? { mimeType: mime } : {})
    } catch (_) {
      ar = new MediaRecorder(streamRef.current)
    }
    answerRecorderRef.current = ar

    ar.ondataavailable = async (e) => {
      if (e.data.size === 0) return
      try {
        const buf = await e.data.arrayBuffer()
        const b64 = arrayBufferToBase64(buf)
        // source: 'answer' lets the backend distinguish these chunks from the
        // continuously-running presentation recorder (recorderRef), which also
        // sends audio_chunk events during Q&A.  Without this tag the backend
        // would mix two independent MediaRecorder streams, producing invalid WebM.
        send({ type: 'audio_chunk', session_id: sessionId, data: b64, mime_type: ar.mimeType || mime, source: 'answer' })
      } catch (err) {
        console.error('[SeminarCoach] answer chunk encode error:', err)
      }
    }
    ar.start(1000)
  }, [sessionId, send])

  const stopAnswerRecording = useCallback(() => {
    const ar = answerRecorderRef.current
    if (!ar || ar.state === 'inactive') {
      // Recorder never started or already stopped — still signal done
      send({ type: 'answer_done', session_id: sessionId })
      return
    }

    // We need to send answer_done AFTER all buffered audio chunks have been
    // encoded and sent.  MediaRecorder.stop() fires a final ondataavailable
    // event asynchronously BEFORE onstop fires.  That ondataavailable handler
    // is also async (arrayBuffer() is a microtask).  So we must wait for:
    //   1. ar.onstop  (recorder has flushed all audio)
    //   2. all in-flight arrayBuffer() awaits to complete (pendingOps == 0)
    // Only then do we send answer_done, guaranteeing the server receives all
    // audio chunks before it tries to transcribe.
    let pendingOps = 0
    let recorderStopped = false

    const maybeFinish = () => {
      if (recorderStopped && pendingOps === 0) {
        send({ type: 'answer_done', session_id: sessionId })
      }
    }

    // Override ondataavailable to track async encode operations
    ar.ondataavailable = async (e) => {
      if (e.data.size === 0) return
      pendingOps++
      try {
        const buf = await e.data.arrayBuffer()
        const b64 = arrayBufferToBase64(buf)
        send({
          type: 'audio_chunk',
          session_id: sessionId,
          data: b64,
          mime_type: ar.mimeType || mimeTypeRef.current,
          source: 'answer',
        })
      } catch (err) {
        console.error('[SeminarCoach] answer chunk encode error:', err)
      } finally {
        pendingOps--
        maybeFinish()
      }
    }

    ar.onstop = () => {
      recorderStopped = true
      maybeFinish()
    }

    ar.stop()
  }, [sessionId, send])

  return { start, stop, setVideoRef, recording, startAnswerRecording, stopAnswerRecording, streamRef }
}

// ── Frame capture helper ──────────────────────────────────────────────────────
function _captureFrame(stream, canvas, callback) {
  const track = stream.getVideoTracks()[0]
  if (!track) return
  const capture = new ImageCapture(track)
  capture.grabFrame().then((bitmap) => {
    canvas.width = 320
    canvas.height = 240
    canvas.getContext('2d').drawImage(bitmap, 0, 0, 320, 240)
    callback(canvas.toDataURL('image/jpeg', 0.7).split(',')[1])
  }).catch(() => { /* ImageCapture not supported everywhere — skip silently */ })
}
