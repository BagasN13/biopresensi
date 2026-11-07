export default function AppFooter({ session, threshold }) {
  return (
    <footer className="app-footer">
      <div className="app-footer__inner">
        <div className="app-footer__left">
          <span className="dot dot--success" />
          <span>LABORATORIUM INFORMATIKA GEDUNG E · KELOMPOK 1 BIOMETRIC RESEARCH</span>
        </div>
        <div className="app-footer__right">
          <span>ENGINE: OPENCV DNN (YUNET) · EMBEDDER: SFACE 128-D L2</span>
          <span>SIMILARITY THRESHOLD: τ ≥ {threshold.toFixed(2)}</span>
          <span>DATA: SQLITE · {session.open ? 'SESI BERJALAN' : 'SESI DITUTUP'}</span>
        </div>
      </div>
    </footer>
  )
}
