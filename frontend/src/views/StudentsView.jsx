import { useEffect, useMemo, useRef, useState } from 'react'
import EnrollModal from '../components/EnrollModal'
import Icon from '../components/Icon'
import { downloadCsv } from '../utils/csv'

const FILE_PATTERN = /^S\d{2}_[a-z]+_[a-z]+_[1-2]\.jpg$/
const MIN_WIDTH = 640
const MIN_HEIGHT = 480
const COMPLETE_PHOTOS = 28

function readImageSize(file) {
  return new Promise((resolve, reject) => {
    const url = URL.createObjectURL(file)
    const image = new Image()
    image.onload = () => {
      URL.revokeObjectURL(url)
      resolve({ width: image.naturalWidth, height: image.naturalHeight })
    }
    image.onerror = () => {
      URL.revokeObjectURL(url)
      reject(new Error('unreadable'))
    }
    image.src = url
  })
}

export default function StudentsView({
  students,
  reserveSubjects,
  onAddStudent,
  onEnrollPhoto,
}) {
  const [query, setQuery] = useState('')
  const [filter, setFilter] = useState('all')
  const [selectedId, setSelectedId] = useState(students[0]?.id ?? '')
  const [showReserve, setShowReserve] = useState(false)
  const [modalOpen, setModalOpen] = useState(false)
  const [fileReport, setFileReport] = useState(null)

  useEffect(() => {
    if (!students.some((student) => student.id === selectedId)) {
      setSelectedId(students[0]?.id ?? '')
    }
  }, [students, selectedId])

  useEffect(() => {
    setFileReport(null)
  }, [selectedId])

  const completeCount = students.filter((student) => student.photos >= COMPLETE_PHOTOS).length
  const totalPhotos = students.reduce((sum, student) => sum + student.photos, 0)
  const verifiedPercent = students.length
    ? Math.round((completeCount / students.length) * 100)
    : 0
  const averagePhotos = students.length ? Math.round(totalPhotos / students.length) : 0

  const nextCode = useMemo(() => {
    const max = students.reduce(
      (highest, student) => Math.max(highest, Number(student.id.slice(1)) || 0),
      0,
    )
    return `S${String(max + 1).padStart(2, '0')}`
  }, [students])

  const filtered = useMemo(() => {
    const normalized = query.trim().toLowerCase()
    return students.filter((student) => {
      const matchesQuery =
        !normalized ||
        student.name.toLowerCase().includes(normalized) ||
        student.nim.includes(normalized) ||
        student.id.toLowerCase().includes(normalized)
      const matchesFilter = filter === 'all' || student.photos >= COMPLETE_PHOTOS
      return matchesQuery && matchesFilter
    })
  }, [students, query, filter])

  const selected =
    students.find((student) => student.id === selectedId) ?? filtered[0] ?? null

  async function handleEnroll(payload) {
    const student = await onAddStudent(payload)
    setSelectedId(student.id)
    setQuery('')
    setFilter('all')
    return student
  }

  async function handleFile(file) {
    if (!file || !selected) return
    const studentId = selected.id

    if (!/^image\/jpeg$/.test(file.type)) {
      setFileReport({
        name: file.name,
        valid: false,
        message: 'Berkas harus berformat JPG/JPEG.',
      })
      return
    }

    if (!FILE_PATTERN.test(file.name)) {
      setFileReport({
        name: file.name,
        valid: false,
        message: 'Nama berkas harus mengikuti pola ^S[0-9]{2}_[a-z]+_[a-z]+_[1-2]\\.jpg',
      })
      return
    }

    if (!file.name.startsWith(`${studentId}_`)) {
      setFileReport({
        name: file.name,
        valid: false,
        message: `Kode subjek pada nama berkas harus ${studentId}.`,
      })
      return
    }

    if (file.size > 5 * 1024 * 1024) {
      setFileReport({
        name: file.name,
        valid: false,
        message: 'Ukuran berkas maksimal 5 MB.',
      })
      return
    }

    let size
    try {
      size = await readImageSize(file)
    } catch {
      setFileReport({
        name: file.name,
        valid: false,
        message: 'Berkas gambar tidak dapat dibaca.',
      })
      return
    }

    if (size.width < MIN_WIDTH || size.height < MIN_HEIGHT) {
      setFileReport({
        name: file.name,
        valid: false,
        message: `Resolusi minimal ${MIN_WIDTH}×${MIN_HEIGHT} piksel. Berkas ini ${size.width}×${size.height}.`,
      })
      return
    }

    try {
      const student = await onEnrollPhoto(studentId, file)
      setFileReport({
        name: file.name,
        valid: true,
        message: `Tersimpan. ${student.photos} sampel enrollment untuk ${studentId}.`,
      })
    } catch (error) {
      setFileReport({
        name: file.name,
        valid: false,
        message: error.message || 'Foto gagal diunggah ke server.',
      })
    }
  }

  function handleFileInput(event) {
    const file = event.target.files?.[0]
    event.target.value = ''
    handleFile(file)
  }

  function handleDrop(event) {
    event.preventDefault()
    handleFile(event.dataTransfer.files?.[0])
  }

  function exportStudents() {
    downloadCsv('data-mahasiswa.csv', [
      ['kode', 'nama', 'nim', 'program', 'jumlah_foto'],
      ...students.map((student) => [
        student.id,
        student.name,
        student.nim,
        student.program,
        student.photos,
      ]),
    ])
  }

  return (
    <div className="data-shell">
      <section className="command-strip">
        <div className="command-strip__inner">
          <div>
            <div className="command-strip__title">
              <h1>Data Mahasiswa &amp; Enrollment</h1>
              <span className="badge badge--dark">{students.length} Subjek Terdaftar</span>
            </div>
            <p className="command-strip__desc">
              Kelola sampel citra biometrik wajah kelas Gedung E untuk sistem presensi YuNet +
              SFace.
            </p>
          </div>
          <div className="command-strip__actions">
            <button type="button" className="btn btn--surface" onClick={exportStudents}>
              <Icon name="download" size={18} />
              Ekspor Data
            </button>
            <button
              type="button"
              className="btn btn--primary btn--sm"
              onClick={() => setModalOpen(true)}
            >
              <Icon name="person_add" size={18} />
              + Tambah / Enroll Mahasiswa
            </button>
          </div>
        </div>
      </section>

      <div className="metrics">
        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Total Mahasiswa</span>
            <div className="metric__value">
              {students.length}
              <small>subjek terdaftar</small>
            </div>
            <span
              className={`metric__foot ${verifiedPercent === 100 ? 'metric__foot--success' : ''}`}
            >
              {verifiedPercent}% Terverifikasi
            </span>
          </div>
          <div className="metric__icon">
            <Icon name="group" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Total Sampel Citra</span>
            <div className="metric__value">
              {totalPhotos}
              <small>Foto (14 Skenario × 2 Rep)</small>
            </div>
            <span className="metric__foot">{averagePhotos} Frame per Mahasiswa</span>
          </div>
          <div className="metric__icon">
            <Icon name="photo_library" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Status Galeri Biometrik</span>
            <div className="metric__value">
              {totalPhotos > 0 ? 'Aktif' : 'Kosong'}
              <small>{totalPhotos > 0 ? '· Siap Scan' : '· Belum bisa mengenali'}</small>
            </div>
            <span className="metric__foot">
              {totalPhotos > 0
                ? 'YuNet + SFace · Open-Set 1:N'
                : 'Unggah foto enrollment untuk mengaktifkan'}
            </span>
          </div>
          <div
            className={`metric__icon ${totalPhotos > 0 ? 'metric__icon--success' : ''}`}
          >
            <Icon name={totalPhotos > 0 ? 'verified' : 'photo_library'} size={24} />
          </div>
        </div>
      </div>

      <div className="data-content">
        <div className="data-grid">
          <section className="data-left">
            <div className="card card--border toolbar">
              <div className="search">
                <Icon name="search" size={18} />
                <input
                  type="search"
                  value={query}
                  onChange={(event) => setQuery(event.target.value)}
                  placeholder="Cari Nama, NIM, atau ID..."
                  aria-label="Cari mahasiswa"
                />
              </div>
              <div className="filters">
                <span className="filters__label">Filter:</span>
                <button
                  type="button"
                  className={`chip-btn ${filter === 'all' ? 'is-active' : ''}`}
                  onClick={() => setFilter('all')}
                >
                  Semua ({students.length})
                </button>
                <button
                  type="button"
                  className={`chip-btn ${filter === 'complete' ? 'is-active' : ''}`}
                  onClick={() => setFilter('complete')}
                >
                  Lengkap ({completeCount})
                </button>
              </div>
            </div>

            <div className="card card--border">
              <div className="student-list">
                <div className="student-list__head">
                  <strong>
                    Daftar Mahasiswa Terdaftar ({filtered.length} Mahasiswa)
                  </strong>
                  <span className="student-list__hint">Klik baris untuk melihat detail</span>
                </div>

                {filtered.length === 0 ? (
                  <p className="empty-note">
                    Tidak ada mahasiswa yang cocok dengan pencarian atau filter.
                  </p>
                ) : (
                  filtered.map((student) => (
                    <button
                      key={student.id}
                      type="button"
                      className={`student-row ${
                        selected?.id === student.id ? 'is-selected' : ''
                      }`}
                      aria-pressed={selected?.id === student.id}
                      onClick={() => setSelectedId(student.id)}
                    >
                      <span className="student-row__left">
                        <span className="avatar">{student.initials}</span>
                        <span className="student-row__info">
                          <span className="student-row__name">
                            <strong>{student.name}</strong>
                            <span className="code-chip">{student.id}</span>
                            {student.note ? (
                              <span className="note-chip">{student.note}</span>
                            ) : null}
                          </span>
                          <span className="student-row__meta">
                            NIM: {student.nim} · {student.program}
                          </span>
                        </span>
                      </span>
                      <span className="student-row__right">
                        <span
                          className={`count-badge ${
                            student.photos >= COMPLETE_PHOTOS ? '' : 'count-badge--incomplete'
                          }`}
                        >
                          {student.photos} Foto{' '}
                          {student.photos >= COMPLETE_PHOTOS ? '(Lengkap)' : '(Belum lengkap)'}
                        </span>
                        <Icon
                          name="chevron_right"
                          size={20}
                          className="student-row__chevron"
                        />
                      </span>
                    </button>
                  ))
                )}
              </div>
            </div>

            {reserveSubjects.length > 0 ? (
              <>
                <div className="card card--border reserve-note">
                  <span className="reserve-note__left">
                    <Icon name="info" size={18} />
                    Uji Evaluasi Open-Set: {reserveSubjects.length} Subjek Cadangan Terdaftar
                  </span>
                  <button
                    type="button"
                    className="chip-btn"
                    aria-expanded={showReserve}
                    onClick={() => setShowReserve((value) => !value)}
                  >
                    {showReserve ? 'Sembunyikan Cadangan' : 'Lihat Cadangan'}
                  </button>
                </div>

                {showReserve ? (
                  <div className="card card--border reserve-panel">
                    {reserveSubjects.map((subject) => (
                      <div className="reserve-row" key={subject.id}>
                        <div className="log__person">
                          <span className="avatar avatar--sm">{subject.initials}</span>
                          <div>
                            <div className="log__name">{subject.name}</div>
                            <span className="log__id">
                              {subject.id} · {subject.note}
                            </span>
                          </div>
                        </div>
                        <span className="count-badge">{subject.photos} Foto</span>
                      </div>
                    ))}
                  </div>
                ) : null}
              </>
            ) : null}
          </section>

          <section className="data-right">
            <div className="card card--border detail-card">
              <div className="card-head">
                <span className="card-head__title">
                  <Icon name="badge" size={18} />
                  Detail Mahasiswa
                </span>
                <span className="badge badge--dark">TERDAFTAR</span>
              </div>

              {selected ? (
                <div className="detail-person">
                  <div className="detail-person__avatar">
                    <div className="avatar avatar--lg">{selected.initials}</div>
                    <span className="detail-person__code">{selected.id}</span>
                  </div>
                  <div className="detail-person__info">
                    <span className="detail-person__name">{selected.name}</span>
                    <span className="detail-person__meta">NIM: {selected.nim}</span>
                    <span className="detail-person__meta">
                      {selected.program} · Kelas Gedung E
                    </span>
                    {selected.note ? (
                      <span className="detail-person__meta">{selected.note}</span>
                    ) : null}
                  </div>
                </div>
              ) : (
                <p className="empty-note">Pilih mahasiswa dari daftar.</p>
              )}
            </div>

            <div className="card card--border upload-card">
              <div className="card-head">
                <span className="card-head__title card-head__title--lg">
                  <Icon name="cloud_upload" size={18} />
                  Unggah Sampel Foto Mahasiswa
                </span>
              </div>

              {selected ? (
                <>
                  <label
                    className="dropzone"
                    onDragOver={(event) => event.preventDefault()}
                    onDrop={handleDrop}
                  >
                    <input
                      type="file"
                      accept=".jpg,image/jpeg"
                      className="sr-only"
                      onChange={handleFileInput}
                    />
                    <Icon
                      name="add_photo_alternate"
                      size={32}
                      className="dropzone__icon"
                    />
                    <span className="dropzone__title">
                      Tarik &amp; Lepaskan Berkas Foto Di Sini
                    </span>
                    <span className="dropzone__hint">
                      JPEG min. 640×480, maks. 5 MB · nama berkas:{' '}
                      {selected.id}_ekspresi_netral_1.jpg
                    </span>
                    <span className="dropzone__button">Pilih File dari Komputer</span>
                  </label>

                  <div className="upload-foot">
                    <span>
                      Model otomatis memverifikasi landmark wajah &amp; bounding box YuNet
                    </span>
                    <span className="upload-foot__ok">Validasi Aktif</span>
                  </div>

                  {fileReport ? (
                    <div className="file-report">
                      <span className="file-report__name">{fileReport.name}</span>
                      <span
                        className={`validate-badge ${
                          fileReport.valid
                            ? 'validate-badge--valid'
                            : 'validate-badge--invalid'
                        }`}
                      >
                        <Icon
                          name={fileReport.valid ? 'check_circle' : 'cancel'}
                          size={16}
                        />
                        {fileReport.valid ? 'VALID' : 'INVALID'}
                      </span>
                      <span className="file-report__msg">{fileReport.message}</span>
                    </div>
                  ) : null}
                </>
              ) : (
                <p className="empty-note">
                  Pilih mahasiswa terlebih dahulu untuk mengunggah sampel.
                </p>
              )}
            </div>
          </section>
        </div>
      </div>

      {modalOpen ? (
        <EnrollModal
          nextCode={nextCode}
          existingNims={students.map((student) => student.nim)}
          onClose={() => setModalOpen(false)}
          onSubmit={handleEnroll}
        />
      ) : null}
    </div>
  )
}
