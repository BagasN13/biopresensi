import { useMemo } from 'react'
import Icon from '../components/Icon'

export default function RecapView({ session, students, attendance, onCorrect, onExport }) {
  const rows = useMemo(() => {
    return [...students]
      .sort((a, b) => a.id.localeCompare(b.id))
      .map((student) => ({
        student,
        record:
          attendance.find((item) => item.studentId === student.id) ?? null,
      }))
  }, [students, attendance])

  const present = rows.filter((row) => row.record)
  const absent = rows.filter((row) => !row.record)
  const scored = present.filter((row) => typeof row.record.score === 'number')
  const averageScore = scored.length
    ? scored.reduce((sum, row) => sum + row.record.score, 0) / scored.length
    : null

  return (
    <div className="recap-shell">
      <section className="command-strip">
        <div className="command-strip__inner">
          <div>
            <div className="command-strip__title">
              <h1>Rekap &amp; Koreksi Dosen</h1>
              <span className="badge badge--dark">
                {present.length} / {students.length} Hadir
              </span>
            </div>
            <p className="command-strip__desc">
              {session.title} · {session.room} · Status sesi:{' '}
              {session.open ? 'berjalan' : 'ditutup'}.
            </p>
          </div>
          <div className="command-strip__actions">
            <button type="button" className="btn btn--surface" onClick={onExport}>
              <Icon name="download" size={18} />
              Ekspor CSV
            </button>
          </div>
        </div>
      </section>

      <div className="recap-summary">
        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Tercatat Hadir</span>
            <div className="metric__value">{present.length}</div>
            <span className="metric__foot">dari {students.length} mahasiswa</span>
          </div>
          <div className="metric__icon metric__icon--success">
            <Icon name="how_to_reg" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Tidak Hadir</span>
            <div className="metric__value">{absent.length}</div>
            <span className="metric__foot">belum tercatat pada sesi ini</span>
          </div>
          <div className="metric__icon">
            <Icon name="person_off" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Rata-rata Skor Cosine</span>
            <div className="metric__value">
              {averageScore == null ? '—' : averageScore.toFixed(3)}
            </div>
            <span className="metric__foot">{scored.length} rekaman berskor</span>
          </div>
          <div className="metric__icon">
            <Icon name="balance" size={24} />
          </div>
        </div>
      </div>

      <section className="card card--border table-card">
        <div className="section-head">
          <h2>Daftar Hadir — {session.title}</h2>
          <span className="badge badge--muted">{session.room}</span>
        </div>

        <div className="table-scroll">
          <table className="data-table">
            <caption className="sr-only">
              Rekap kehadiran sesi {session.title}
            </caption>
            <thead>
              <tr>
                <th scope="col">Kode</th>
                <th scope="col">Nama</th>
                <th scope="col">NIM</th>
                <th scope="col">Waktu</th>
                <th scope="col">Skor</th>
                <th scope="col">Metode</th>
                <th scope="col">Status</th>
                <th scope="col">Aksi</th>
              </tr>
            </thead>
            <tbody>
              {rows.length === 0 ? (
                <tr>
                  <td colSpan="8" className="empty-note">
                    Belum ada mahasiswa terdaftar.
                  </td>
                </tr>
              ) : (
                rows.map(({ student, record }) => (
                  <tr key={student.id}>
                    <td>
                      <span className="code-chip">{student.id}</span>
                    </td>
                    <td className="data-table__name">{student.name}</td>
                    <td className="data-table__mono">{student.nim}</td>
                    <td className="data-table__mono">{record?.time ?? '—'}</td>
                    <td className="data-table__mono">
                      {record?.score != null ? record.score.toFixed(3) : '—'}
                    </td>
                    <td className="data-table__mono">{record?.method ?? '—'}</td>
                    <td>
                      <span
                        className={`status-pill ${
                          record ? 'status-pill--present' : 'status-pill--absent'
                        }`}
                      >
                        {record ? 'Hadir' : 'Tidak Hadir'}
                      </span>
                    </td>
                    <td>
                      <label className="sr-only" htmlFor={`status-${student.id}`}>
                        Status {student.name}
                      </label>
                      <select
                        id={`status-${student.id}`}
                        className="status-select"
                        value={record ? 'Hadir' : 'Tidak Hadir'}
                        onChange={(event) =>
                          onCorrect({
                            studentId: student.id,
                            status: event.target.value,
                          })
                        }
                      >
                        <option value="Hadir">Hadir</option>
                        <option value="Tidak Hadir">Tidak Hadir</option>
                      </select>
                    </td>
                  </tr>
                ))
              )}
            </tbody>
          </table>
        </div>

        <p className="table-note">
          Koreksi manual disimpan ke database SQLite dengan metode “Koreksi” dan waktu
          saat ini. Ekspor CSV dihasilkan langsung oleh backend.
        </p>
      </section>
    </div>
  )
}
