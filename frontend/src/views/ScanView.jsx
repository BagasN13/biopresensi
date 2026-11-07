import { useEffect, useMemo, useRef, useState } from 'react'
import * as api from '../api/client'
import Icon from '../components/Icon'
import { formatDuration } from '../utils/format'

const CAMERA_SOURCE_LABELS = {
  droidcam: 'DroidCam (HP)',
  virtual: 'Kamera virtual',
  webcam: 'Webcam laptop',
}

const cameraSourceLabel = (source) => CAMERA_SOURCE_LABELS[source] ?? null

export default function ScanView({
  session,
  students,
  attendance,
  cameras,
  cameraIndex,
  cameraCatalogState,
  cameraStatus,
  onCameraChange,
  onRefreshCameras,
  elapsed,
  threshold,
  onThresholdChange,
  onToggleSession,
  sessionBusy,
}) {
  const [paused, setPaused] = useState(false)
  const [detection, setDetection] = useState(null)
  const seenAttendance = useRef(null)

  const presentIds = useMemo(
    () => new Set(attendance.map((record) => record.studentId)),
    [attendance],
  )
  const present = useMemo(
    () => students.filter((student) => presentIds.has(student.id)),
    [students, presentIds],
  )
  const absent = useMemo(
    () => students.filter((student) => !presentIds.has(student.id)),
    [students, presentIds],
  )

  const total = students.length
  const presentPercent = total ? Math.round((present.length / total) * 100) : 0

  const activeIndex = cameraIndex ?? cameraStatus?.index ?? null
  const selectedCamera =
    cameras.find((camera) => camera.index === activeIndex) ??
    (cameraStatus?.index != null
      ? {
          index: cameraStatus.index,
          label: cameraStatus.name || cameraStatus.label || `Kamera ${cameraStatus.index + 1}`,
          name: cameraStatus.name ?? null,
          source: cameraStatus.source ?? null,
          width: cameraStatus.width,
          height: cameraStatus.height,
        }
      : cameras[0] ?? null)
  const cameraConnected = Boolean(cameraStatus?.connected)
  const activeStatusMatches =
    cameraStatus?.index != null && cameraStatus.index === selectedCamera?.index
  const cameraWidth = activeStatusMatches
    ? cameraStatus.width ?? selectedCamera?.width
    : selectedCamera?.width ?? cameraStatus?.width
  const cameraHeight = activeStatusMatches
    ? cameraStatus.height ?? selectedCamera?.height
    : selectedCamera?.height ?? cameraStatus?.height
  const resolution =
    cameraWidth && cameraHeight ? `${cameraWidth}×${cameraHeight}` : null
  const cameraSource = selectedCamera?.source ?? cameraStatus?.source ?? null

  // Tampilkan konfirmasi singkat saat backend mencatat wajah baru.
  useEffect(() => {
    const ids = new Set(attendance.map((record) => record.id))
    if (seenAttendance.current === null) {
      seenAttendance.current = ids
      return
    }
    const fresh = attendance.filter((record) => !seenAttendance.current.has(record.id))
    seenAttendance.current = ids
    const automatic = [...fresh].reverse().find((record) => record.method === 'Otomatis')
    if (!automatic) return
    const student = students.find((item) => item.id === automatic.studentId)
    if (student) {
      setDetection({ student, score: automatic.score, at: Date.now() })
    }
  }, [attendance, students])

  useEffect(() => {
    if (!detection) return undefined
    const timer = setTimeout(() => setDetection(null), 6000)
    return () => clearTimeout(timer)
  }, [detection])

  useEffect(() => {
    if (!session.open) setDetection(null)
  }, [session.open])

  const log = useMemo(() => {
    return [...attendance]
      .reverse()
      .map((record) => ({
        ...record,
        student: students.find((student) => student.id === record.studentId),
      }))
      .filter((record) => record.student)
  }, [attendance, students])

  let statusText = 'Status: Mendeteksi Wajah · Siap Scan'
  if (!session.open) statusText = 'Sesi ditutup · feed kamera berhenti'
  else if (paused) statusText = 'Feed dijeda oleh dosen'
  else if (detection) {
    statusText = `Terverifikasi: ${detection.student.name} · ${detection.student.id}`
  } else if (!cameraStatus) statusText = 'Menghubungkan ke server kamera…'
  else if (cameraStatus.last_error && !cameraConnected) {
    statusText =
      cameraSource === 'droidcam'
        ? `${selectedCamera?.label ?? 'DroidCam'} belum tersambung · buka aplikasi DroidCam di HP`
        : `Kamera: ${cameraStatus.last_error}`
  } else if (!cameraConnected) statusText = 'Menyalakan kamera…'
  else if (cameraStatus.gallery === 0) {
    statusText = 'Galeri kosong · unggah foto enrollment lebih dulu'
  } else if (cameraStatus.faces > 0) {
    statusText = `${cameraStatus.faces} wajah terdeteksi · ${cameraStatus.recognized} dikenali`
  }

  const modeLabel = !session.open
    ? 'Mode Berhenti'
    : paused
      ? 'Mode Jeda'
      : cameraConnected
        ? 'Mode Aktif'
        : 'Menyambung'

  const cameraChip = selectedCamera
    ? cameraSourceLabel(cameraSource) ?? resolution ?? 'Siap'
    : cameraCatalogState === 'loading'
      ? 'Memindai…'
      : cameraCatalogState === 'error'
        ? 'Gagal memindai'
        : 'Tidak tersedia'

  const live = session.open && !paused

  return (
    <div className="scan-shell">
      <section className="card session-panel">
        <div className="session-panel__meta">
          <div className="session-panel__statusline">
            <span className={`badge ${session.open ? 'badge--dark' : 'badge--muted'}`}>
              Status: {session.open ? 'Berjalan (Active)' : 'Ditutup (Closed)'}
            </span>
            <span className="session-panel__clock">
              <Icon name="schedule" size={14} />
              T-Mulai: {session.startClock}
            </span>
            <span className="session-panel__clock">
              Durasi: <strong>{formatDuration(elapsed)}</strong>
            </span>
          </div>

          <div className="session-panel__title">
            <h1>{session.title}</h1>
            <span className="session-panel__sub">
              {session.room} · {session.mode}
            </span>
          </div>
        </div>

        <div className="session-panel__controls">
          <div className="threshold">
            <div className="threshold__row">
              <span>Ambang Cosine (τ)</span>
              <span className="threshold__value">{threshold.toFixed(3)}</span>
            </div>
            <div className="threshold__sliderrow">
              <input
                className="threshold__slider"
                type="range"
                min="0.40"
                max="0.85"
                step="0.01"
                value={threshold}
                aria-label="Ambang cosine"
                onChange={(event) => onThresholdChange(Number(event.target.value))}
              />
              <span className="threshold__hint">SFace</span>
            </div>
          </div>

          <div className="session-panel__buttons">
            <button
              type="button"
              className="btn"
              onClick={() => setPaused((value) => !value)}
              disabled={!session.open}
            >
              <Icon name={paused ? 'play_arrow' : 'pause'} size={18} />
              <span>{paused ? 'Lanjutkan Feed' : 'Jeda Feed'}</span>
            </button>
            <button
              type="button"
              className={`btn ${session.open ? 'btn--primary' : 'btn--closed'}`}
              onClick={onToggleSession}
              disabled={sessionBusy}
            >
              <Icon name={session.open ? 'stop_circle' : 'play_circle'} size={18} />
              <span>{session.open ? 'Tutup Sesi Kuliah' : 'Buka Kembali Sesi'}</span>
            </button>
          </div>
        </div>
      </section>

      <div className="scan-grid">
        <div className="scan-col--main">
          <div className="camera-card">
            <div className="camera-bar">
              <div className="camera-bar__left">
                <span className={`dot ${cameraConnected ? 'dot--success' : 'dot--muted'}`} />
                <label className="camera-bar__label" htmlFor="camera-select">
                  Kamera Kelas
                </label>
                <select
                  id="camera-select"
                  className="camera-select"
                  value={selectedCamera?.index ?? ''}
                  disabled={
                    cameraCatalogState !== 'ready' || sessionBusy || cameras.length === 0
                  }
                  onChange={(event) => onCameraChange(Number(event.target.value))}
                >
                  {cameraCatalogState === 'loading' ? (
                    <option value="">Memindai kamera…</option>
                  ) : null}
                  {cameraCatalogState === 'empty' ? (
                    <option value="">Tidak ada kamera terdeteksi</option>
                  ) : null}
                  {cameraCatalogState === 'error' ? (
                    <option value="">Gagal memindai kamera</option>
                  ) : null}
                  {cameras.map((camera) => {
                    const source = cameraSourceLabel(camera.source)
                    return (
                      <option key={camera.index} value={camera.index}>
                        {camera.label}
                        {source ? ` — ${source}` : ''} · {camera.width}×{camera.height}
                      </option>
                    )
                  })}
                </select>
                <button
                  type="button"
                  className="icon-btn"
                  onClick={onRefreshCameras}
                  aria-label="Pindai ulang kamera"
                  title="Pindai ulang kamera"
                >
                  <Icon name="refresh" size={18} />
                </button>
              </div>
              <span className="camera-bar__chip">{cameraChip}</span>
            </div>

            <div className="camera-view">
              {live && selectedCamera ? (
                <img
                  key={`${session.id}-${selectedCamera.index}-${cameraStatus?.index ?? ''}`}
                  className="camera-stream"
                  src={api.cameraStreamUrl(session.id, selectedCamera.index)}
                  alt="Stream kamera kelas dengan kotak deteksi wajah"
                />
              ) : (
                <div className="camera-view__mock">
                  {live ? 'Menyiapkan kamera' : session.open ? 'Feed dijeda' : 'Kamera berhenti'}
                  <span>
                    {live
                      ? 'Menunggu kamera kelas terhubung ke server.'
                      : session.open
                        ? 'Tekan Lanjutkan Feed untuk menampilkan kamera.'
                        : 'Buka sesi untuk menyalakan kamera kelas.'}
                  </span>
                </div>
              )}

              <div className="camera-crosshair" aria-hidden="true">
                <span className="camera-crosshair__h" />
                <span className="camera-crosshair__v" />
                <span className="camera-crosshair__ring" />
              </div>

              {detection ? (
                <div className="camera-flash">
                  <Icon name="verified" size={16} />
                  <span>
                    {detection.student.name}
                    {detection.score != null ? ` · ${detection.score.toFixed(3)}` : ''}
                  </span>
                </div>
              ) : null}

              <div className="camera-status">
                <div className="camera-status__left">
                  <span
                    className={`dot ${
                      session.open && !paused && cameraConnected
                        ? 'dot--success'
                        : 'dot--muted'
                    }`}
                  />
                  <span>{statusText}</span>
                </div>
                <div className="camera-status__right">
                  <Icon
                    name={
                      session.open && !paused && cameraConnected
                        ? 'check_circle'
                        : 'pause_circle'
                    }
                    size={14}
                  />
                  <span>{modeLabel}</span>
                </div>
              </div>
            </div>
          </div>

          <div className="card diag-strip">
            <div className="diag-strip__items">
              <span>
                <strong>Kamera:</strong>{' '}
                {selectedCamera
                  ? `${selectedCamera.label}${resolution ? ` (${resolution})` : ''}`
                  : 'Belum terdeteksi'}
              </span>
              <span>·</span>
              <span>
                <strong>Algoritma:</strong> {session.engine}
              </span>
              <span>·</span>
              <span>
                <strong>Galeri:</strong> {cameraStatus?.gallery ?? 0} embedding
              </span>
            </div>
            <span className="diag-strip__sync">
              <Icon name="sync" size={16} />
              {cameraConnected ? 'SINKRONISASI AKTIF' : 'MENUNGGU KAMERA'}
            </span>
          </div>
        </div>

        <div className="scan-col--side">
          <section className="card presence">
            <div className="presence__head">
              <div className="presence__title">
                <Icon name="how_to_reg" size={20} />
                Presensi Kelas
              </div>
              <span className="presence__total">Total Mahasiswa: {total}</span>
            </div>

            <div className="presence__stats">
              <div className="stat-box">
                <span className="stat-box__label">Tercatat Hadir</span>
                <div className="stat-box__value">
                  {present.length}
                  <small>/ {total}</small>
                </div>
                <div>
                  <div className="stat-box__bar">
                    <div className="stat-box__fill" style={{ width: `${presentPercent}%` }} />
                  </div>
                  <span className="stat-box__caption">{presentPercent}% Kehadiran</span>
                </div>
              </div>

              <div className="stat-box">
                <span className="stat-box__label">Belum Hadir</span>
                <div className="stat-box__value">
                  {absent.length}
                  <small>/ {total}</small>
                </div>
                <div>
                  <div className="stat-box__bar">
                    <div
                      className="stat-box__fill stat-box__fill--secondary"
                      style={{ width: `${100 - presentPercent}%` }}
                    />
                  </div>
                  <span className="stat-box__caption stat-box__caption--secondary">
                    {100 - presentPercent}% Sisa
                  </span>
                </div>
              </div>
            </div>

            <div className="cooldown">
              <span className="cooldown__label">
                <Icon name="verified_user" size={18} />
                Anti-Duplicate Cooldown
              </span>
              <span className="cooldown__value">
                {session.open ? 'Aktif (30m)' : 'Nonaktif'}
              </span>
            </div>

            <div className="log">
              <div className="log__head">
                <span>Log Kehadiran</span>
                <span>{attendance.length} tercatat</span>
              </div>
              {log.length === 0 ? (
                <p className="log__empty">Belum ada kehadiran tercatat pada sesi ini.</p>
              ) : (
                <div className="log__list">
                  {log.map((record) => (
                    <div className="log__row" key={record.id}>
                      <div className="log__person">
                        <span className="avatar avatar--sm">
                          {record.student.initials}
                        </span>
                        <div>
                          <div className="log__name">{record.student.name}</div>
                          <span className="log__id">
                            {record.student.id} · {record.method}
                          </span>
                        </div>
                      </div>
                      <div className="log__right">
                        <span className="log__time">{record.time}</span>
                        <span className="log__score">
                          {record.score == null ? 'Koreksi' : record.score.toFixed(3)}
                        </span>
                      </div>
                    </div>
                  ))}
                </div>
              )}
            </div>
          </section>
        </div>
      </div>
    </div>
  )
}
