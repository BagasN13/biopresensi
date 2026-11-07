import Icon from './Icon'

const NAV_ITEMS = [
  { id: 'scan', label: 'Live Session & Scan' },
  { id: 'students', label: 'Data Mahasiswa & Enrollment' },
  { id: 'recap', label: 'Rekap & Koreksi Dosen' },
  { id: 'evaluation', label: 'Laporan Evaluasi Model' },
]

export default function AppHeader({ view, onNavigate, session, online = true }) {
  return (
    <header className="app-header">
      <div className="app-header__inner">
        <div className="app-header__top">
          <div className="brand">
            <span className="brand__name">
              <Icon name="fingerprint" size={20} />
              BioPresensi
            </span>
            <span className="divider-v" />
            <span className="brand__title">Sistem Biometrik</span>
            <span className="badge badge--dark">{session.className}</span>
          </div>

          <div className="header-meta">
            <span className="connection">
              <span className={`dot ${online ? 'dot--success' : 'dot--muted'}`} />
              {online ? 'Online & Connected' : 'Backend terputus'}
            </span>
            <span className="divider-v" />
            <div className="user">
              <div className="user__text">
                <strong>{session.lecturer}</strong>
                <span>{session.lecturerRole}</span>
              </div>
              <div className="avatar-circle">
                <Icon name="person" size={18} />
              </div>
            </div>
          </div>
        </div>

        <div className="app-header__bottom">
          <nav className="app-nav" aria-label="Navigasi utama">
            {NAV_ITEMS.map((item) => (
              <button
                key={item.id}
                type="button"
                className={`app-nav__item ${view === item.id ? 'is-active' : ''}`}
                aria-current={view === item.id ? 'page' : undefined}
                onClick={() => onNavigate(item.id)}
              >
                {item.label}
              </button>
            ))}
          </nav>

          <div className="session-clock">
            <Icon name="schedule" size={16} />
            <span>
              {session.open ? 'SESI AKTIF' : 'SESI DITUTUP'}: {session.label} ·{' '}
              {session.timeWindow}
            </span>
          </div>
        </div>
      </div>
    </header>
  )
}
