import Icon from '../components/Icon'

const toPercent = (value) =>
  typeof value === 'number' && Number.isFinite(value)
    ? `${(value * 100).toFixed(1)}%`
    : '—'

function formatDate(value) {
  if (!value) return null
  const date = new Date(value)
  if (Number.isNaN(date.getTime())) return null
  return date.toLocaleString('id-ID', {
    dateStyle: 'medium',
    timeStyle: 'short',
  })
}

function CommandStrip({ session, badge, generated }) {
  return (
    <section className="command-strip">
      <div className="command-strip__inner">
        <div>
          <div className="command-strip__title">
            <h1>Laporan Evaluasi Model</h1>
            <span className="badge badge--muted">{badge}</span>
          </div>
          <p className="command-strip__desc">
            Ringkasan metrik open-set 1:N untuk protokol split galeri/probe pada PRD bagian 9.
            {generated ? ` Dibuat ${generated}.` : ''}
          </p>
        </div>
        <span className="badge badge--dark">Sesi: {session.title}</span>
      </div>
    </section>
  )
}

export default function EvaluationView({ session, evaluation }) {
  const generated = formatDate(evaluation?.generatedAt)
  const available = Boolean(evaluation?.available && evaluation?.rank1 != null)

  if (!available) {
    return (
      <div className="data-shell">
        <CommandStrip session={session} badge="Belum Ada Laporan" />

        <section className="card card--border eval-empty">
          <div className="eval-empty__icon">
            <Icon name="science" size={32} />
          </div>
          <h2>Laporan evaluasi belum tersedia</h2>
          <p>
            {evaluation?.message ||
              'Jalankan skrip evaluasi pada dataset fotorealistis lebih dulu.'}
          </p>
          <pre className="eval-empty__code">
            backend\.venv\Scripts\python.exe backend\evaluate.py --dataset
            &lt;folder-dataset&gt; --unknown S09,S10
          </pre>
          <p className="eval-empty__hint">
            Dataset mengikuti pola nama <code>S01_ekspresi_netral_1.jpg</code> (galeri) dan{' '}
            <code>..._2.jpg</code> (probe). Setelah itu muat ulang halaman ini.
          </p>
        </section>
      </div>
    )
  }

  const { dataset } = evaluation

  return (
    <div className="data-shell">
      <CommandStrip session={session} badge="Laporan Backend" generated={generated} />

      <div className="eval-metrics">
        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">Rank-1</span>
            <div className="metric__value">{toPercent(evaluation.rank1)}</div>
            <span className="metric__foot">Closed-set identification</span>
          </div>
          <div className="metric__icon metric__icon--success">
            <Icon name="verified" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">FAR / FMR</span>
            <div className="metric__value">{toPercent(evaluation.far)}</div>
            <span className="metric__foot">Unknown salah diterima</span>
          </div>
          <div className="metric__icon">
            <Icon name="warning" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">FRR / FNMR</span>
            <div className="metric__value">{toPercent(evaluation.frr)}</div>
            <span className="metric__foot">Mahasiswa terdaftar ditolak</span>
          </div>
          <div className="metric__icon">
            <Icon name="person_off" size={24} />
          </div>
        </div>

        <div className="card metric">
          <div className="metric__body">
            <span className="metric__label">EER</span>
            <div className="metric__value">{toPercent(evaluation.eer)}</div>
            <span className="metric__foot">Equal error rate</span>
          </div>
          <div className="metric__icon">
            <Icon name="balance" size={24} />
          </div>
        </div>
      </div>

      <p className="eval-meta">
        {dataset ? (
          <>
            {dataset.records} foto · {dataset.subjects} subjek · galeri {dataset.gallery} ·
            probe {dataset.probes} · threshold τ {evaluation.threshold?.toFixed(3)} · subjek
            unknown {dataset.unknownSubjects?.join(', ') || '—'}
          </>
        ) : null}
      </p>

      <div className="eval-grid">
        <section className="card card--border table-card">
          <div className="section-head">
            <h2>Metrik per Kondisi</h2>
            <span className="badge badge--muted">
              {evaluation.perCondition?.length ?? 0} kondisi
            </span>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">Rank-1 dan FRR per kondisi wajah</caption>
              <thead>
                <tr>
                  <th scope="col">Kondisi</th>
                  <th scope="col">Rank-1</th>
                  <th scope="col">FRR</th>
                </tr>
              </thead>
              <tbody>
                {evaluation.perCondition?.length ? (
                  evaluation.perCondition.map((row) => (
                    <tr key={row.condition}>
                      <td className="data-table__name">{row.condition}</td>
                      <td className="data-table__mono">{toPercent(row.rank1)}</td>
                      <td className="data-table__mono">{toPercent(row.frr)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="3" className="empty-note">
                      Tidak ada data per kondisi.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>

        <section className="card card--border table-card">
          <div className="section-head">
            <h2>Ablation Fitur &amp; Matcher</h2>
            <span className="badge badge--muted">
              {evaluation.ablation?.length ?? 0} konfigurasi
            </span>
          </div>
          <div className="table-scroll">
            <table className="data-table">
              <caption className="sr-only">Perbandingan ablation metode</caption>
              <thead>
                <tr>
                  <th scope="col">Metode</th>
                  <th scope="col">Rank-1</th>
                  <th scope="col">EER</th>
                </tr>
              </thead>
              <tbody>
                {evaluation.ablation?.length ? (
                  evaluation.ablation.map((row) => (
                    <tr key={row.method}>
                      <td className="data-table__name">{row.method}</td>
                      <td className="data-table__mono">{toPercent(row.rank1)}</td>
                      <td className="data-table__mono">{toPercent(row.eer)}</td>
                    </tr>
                  ))
                ) : (
                  <tr>
                    <td colSpan="3" className="empty-note">
                      Tidak ada data ablation.
                    </td>
                  </tr>
                )}
              </tbody>
            </table>
          </div>
        </section>
      </div>
    </div>
  )
}
