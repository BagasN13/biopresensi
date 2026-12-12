import { useCallback, useEffect, useRef, useState } from 'react'
import * as api from './api/client'
import AppFooter from './components/AppFooter'
import AppHeader from './components/AppHeader'
import Icon from './components/Icon'
import EvaluationView from './views/EvaluationView'
import RecapView from './views/RecapView'
import ScanView from './views/ScanView'
import StudentsView from './views/StudentsView'

function StateScreen({ title, message, action }) {
  return (
    <div className="state-screen">
      <div className="card card--border state-card">
        <h1>{title}</h1>
        <p>{message}</p>
        {action}
      </div>
    </div>
  )
}

const VIEWS = ['scan', 'students', 'recap', 'evaluation']

function viewFromHash() {
  const value = window.location.hash.replace('#', '')
  return VIEWS.includes(value) ? value : 'scan'
}

export default function App() {
  const [db, setDb] = useState(null)
  const [loadState, setLoadState] = useState('loading')
  const [loadError, setLoadError] = useState('')
  const [view, setView] = useState(viewFromHash)
  const [elapsed, setElapsed] = useState(0)
  const [threshold, setThreshold] = useState(0.62)
  const [sessionBusy, setSessionBusy] = useState(false)
  const [cameras, setCameras] = useState([])
  const [cameraIndex, setCameraIndex] = useState(null)
  const [cameraCatalogState, setCameraCatalogState] = useState('loading')
  const [cameraRefresh, setCameraRefresh] = useState(0)
  const [cameraStatus, setCameraStatus] = useState(null)
  const [notice, setNotice] = useState('')
  const thresholdTimer = useRef(null)

  const load = useCallback(async () => {
    setLoadState('loading')
    setLoadError('')
    try {
      const data = await api.fetchAppData()
      setDb(data)
      setElapsed(data.session?.elapsedSec ?? 0)
      setThreshold(data.session?.threshold ?? 0.62)
      setLoadState('ready')
    } catch (error) {
      setLoadError(error.message)
      setLoadState('error')
    }
  }, [])

  useEffect(() => {
    load()
  }, [load])

  const refreshDb = useCallback(async () => {
    const data = await api.fetchAppData()
    setDb(data)
    setElapsed(data.session?.elapsedSec ?? 0)
    setThreshold(data.session?.threshold ?? 0.62)
  }, [])

  useEffect(() => {
    if (window.location.hash !== `#${view}`) {
      window.location.hash = view
    }
  }, [view])

  useEffect(() => {
    const onHashChange = () => setView(viewFromHash())
    window.addEventListener('hashchange', onHashChange)
    return () => window.removeEventListener('hashchange', onHashChange)
  }, [])

  const refreshCameraStatus = useCallback(async () => {
    try {
      const status = await api.fetchCameraStatus()
      setCameraStatus(status)
    } catch {
      setCameraStatus(null)
    }
  }, [])

  // Katalog index kamera hanya dipindai sekali, lalu diulang saat pengguna
  // menekan tombol refresh atau saat pemindaian awal belum selesai.
  useEffect(() => {
    if (loadState !== 'ready') return undefined

    let cancelled = false
    let timer
    let attempts = 0

    async function poll() {
      attempts += 1
      try {
        const data = await api.fetchCameras()
        if (cancelled) return
        setCameras(data.cameras)
        if (data.cameras.length > 0) {
          setCameraCatalogState('ready')
        } else if (data.probing && attempts < 8) {
          setCameraCatalogState('loading')
          timer = setTimeout(poll, 2000)
        } else {
          setCameraCatalogState('empty')
        }
      } catch {
        if (!cancelled) setCameraCatalogState('error')
      }
    }

    poll()
    return () => {
      cancelled = true
      clearTimeout(timer)
    }
  }, [loadState, cameraRefresh])

  useEffect(() => {
    if (loadState !== 'ready') return undefined
    refreshCameraStatus()
    const timer = setInterval(refreshCameraStatus, 2000)
    return () => clearInterval(timer)
  }, [loadState, refreshCameraStatus])

  useEffect(() => {
    if (cameraStatus && cameraIndex == null) setCameraIndex(cameraStatus.index)
  }, [cameraStatus, cameraIndex])

  // Pengenalan wajah dicatat backend; UI menyegarkan daftar hadir secara berkala.
  useEffect(() => {
    if (loadState !== 'ready' || !db?.session?.open) return undefined

    const sessionId = db.session.id
    let cancelled = false

    async function tick() {
      try {
        const attendance = await api.fetchAttendance(sessionId)
        if (!cancelled) {
          setDb((previous) => (previous ? { ...previous, attendance } : previous))
        }
      } catch {
        // Biarkan polling berikutnya mencoba lagi.
      }
    }

    tick()
    const timer = setInterval(tick, 2000)
    return () => {
      cancelled = true
      clearInterval(timer)
    }
  }, [loadState, db?.session?.id, db?.session?.open])

  useEffect(() => {
    if (!db?.session?.open) return undefined
    const timer = setInterval(() => setElapsed((value) => value + 1), 1000)
    return () => clearInterval(timer)
  }, [db?.session?.id, db?.session?.open])

  useEffect(
    () => () => {
      clearTimeout(thresholdTimer.current)
    },
    [],
  )

  const handleToggleSession = useCallback(async () => {
    if (!db || sessionBusy) return
    setSessionBusy(true)
    setNotice('')
    try {
      const session = await api.setSessionOpen(db.session.id, !db.session.open)
      setDb((previous) => (previous ? { ...previous, session } : previous))
      setElapsed(session.elapsedSec)
      setThreshold(session.threshold)
      const attendance = await api.fetchAttendance(session.id)
      setDb((previous) => (previous ? { ...previous, attendance } : previous))
      await refreshCameraStatus()
    } catch (error) {
      setNotice(error.message)
    } finally {
      setSessionBusy(false)
    }
  }, [db, sessionBusy, refreshCameraStatus])

  const handleThresholdChange = useCallback(
    (value) => {
      setThreshold(value)
      setDb((previous) =>
        previous
          ? { ...previous, session: { ...previous.session, threshold: value } }
          : previous,
      )
      if (!db?.session?.id) return

      clearTimeout(thresholdTimer.current)
      thresholdTimer.current = setTimeout(async () => {
        try {
          const session = await api.updateThreshold(db.session.id, value)
          setDb((previous) => (previous ? { ...previous, session } : previous))
          setNotice('')
        } catch (error) {
          setNotice(error.message)
        }
      }, 400)
    },
    [db?.session?.id],
  )

  const handleCameraChange = useCallback(async (index) => {
    setCameraIndex(index)
    try {
      const status = await api.selectCamera(index)
      setCameraStatus(status)
      setNotice('')
    } catch (error) {
      setNotice(error.message)
    }
  }, [])

  const handleRefreshCameras = useCallback(() => {
    setCameraCatalogState('loading')
    setCameraRefresh((value) => value + 1)
  }, [])

  const handleAddStudent = useCallback(
    async (payload) => {
      const student = await api.createStudent(payload)
      await refreshDb()
      return student
    },
    [refreshDb],
  )

  const handleUpdateStudent = useCallback(
    async (studentId, payload) => {
      const student = await api.updateStudent(studentId, payload)
      await refreshDb()
      return student
    },
    [refreshDb],
  )

  const handleEnrollPhoto = useCallback(async (studentId, file) => {
    const student = await api.uploadStudentPhoto(studentId, file)
    setDb((previous) =>
      previous
        ? {
            ...previous,
            students: previous.students.map((item) =>
              item.id === student.id ? { ...item, ...student } : item,
            ),
          }
        : previous,
    )
    return student
  }, [])

  const handleValidatePhoto = useCallback(async (studentId, file) => {
    return api.validateStudentPhoto(studentId, file)
  }, [])

  const handleEnrollPhotos = useCallback(async (studentId, files) => {
    const data = await api.enrollStudentPhotos(studentId, files)
    const student = data.student
    setDb((previous) =>
      previous
        ? {
            ...previous,
            students: previous.students.map((item) =>
              item.id === student.id ? { ...item, ...student } : item,
            ),
          }
        : previous,
    )
    return data
  }, [])

  const handleReplacePhoto = useCallback(async (studentId, file) => {
    const student = await api.replaceStudentPhoto(studentId, file)
    setDb((previous) =>
      previous
        ? {
            ...previous,
            students: previous.students.map((item) =>
              item.id === student.id ? { ...item, ...student } : item,
            ),
          }
        : previous,
    )
    return student
  }, [])

  const handleImportStudents = useCallback(
    async (file) => {
      const data = await api.importStudents(file)
      await refreshDb()
      return data.summary
    },
    [refreshDb],
  )

  const handleCorrectAttendance = useCallback(
    async ({ studentId, status }) => {
      if (!db?.session?.id) return
      try {
        const attendance = await api.correctAttendance(
          db.session.id,
          studentId,
          status,
        )
        setDb((previous) => (previous ? { ...previous, attendance } : previous))
        setNotice('')
      } catch (error) {
        setNotice(error.message)
      }
    },
    [db?.session?.id],
  )

  const handleExportRecap = useCallback(() => {
    if (db?.session?.id) api.downloadRecap(db.session.id)
  }, [db?.session?.id])

  if (loadState === 'error') {
    return (
      <StateScreen
        title="Gagal memuat data"
        message={
          loadError ||
          'Data sesi tidak dapat dimuat. Periksa koneksi ke backend atau muat ulang halaman.'
        }
        action={
          <button type="button" className="btn btn--primary btn--sm" onClick={load}>
            Coba Lagi
          </button>
        }
      />
    )
  }

  if (!db) {
    return <StateScreen title="Memuat data" message="Menyiapkan sesi dan daftar mahasiswa…" />
  }

  if (!db.session) {
    return (
      <StateScreen
        title="Belum ada sesi"
        message="Buat sesi baru dari backend atau muat ulang halaman."
        action={
          <button type="button" className="btn btn--primary btn--sm" onClick={load}>
            Muat Ulang
          </button>
        }
      />
    )
  }

  return (
    <div className="app-shell">
      <AppHeader
        view={view}
        onNavigate={setView}
        session={db.session}
        online={cameraStatus !== null}
      />

      <main className="app-main">
        {notice ? (
          <div className="alert" role="alert">
            <Icon name="error" size={18} />
            <span>{notice}</span>
            <button
              type="button"
              className="alert__close"
              onClick={() => setNotice('')}
              aria-label="Tutup peringatan"
            >
              <Icon name="close" size={16} />
            </button>
          </div>
        ) : null}

        {view === 'scan' ? (
          <ScanView
            session={db.session}
            students={db.students}
            attendance={db.attendance}
            cameras={cameras}
            cameraIndex={cameraIndex}
            cameraCatalogState={cameraCatalogState}
            cameraStatus={cameraStatus}
            onCameraChange={handleCameraChange}
            onRefreshCameras={handleRefreshCameras}
            elapsed={elapsed}
            threshold={threshold}
            onThresholdChange={handleThresholdChange}
            onToggleSession={handleToggleSession}
            sessionBusy={sessionBusy}
          />
        ) : null}

        {view === 'students' ? (
          <StudentsView
            students={db.students}
            reserveSubjects={db.reserveSubjects}
            onAddStudent={handleAddStudent}
            onUpdateStudent={handleUpdateStudent}
            onEnrollPhoto={handleEnrollPhoto}
            onValidatePhoto={handleValidatePhoto}
            onEnrollPhotos={handleEnrollPhotos}
            onReplacePhoto={handleReplacePhoto}
            onImportStudents={handleImportStudents}
          />
        ) : null}

        {view === 'recap' ? (
          <RecapView
            session={db.session}
            students={db.students}
            attendance={db.attendance}
            onCorrect={handleCorrectAttendance}
            onExport={handleExportRecap}
          />
        ) : null}

        {view === 'evaluation' ? (
          <EvaluationView session={db.session} evaluation={db.evaluation} />
        ) : null}
      </main>

      <AppFooter session={db.session} threshold={threshold} />
    </div>
  )
}
