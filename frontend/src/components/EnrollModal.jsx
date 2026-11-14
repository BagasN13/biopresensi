import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'

export default function EnrollModal({ nextCode, existingNims, onClose, onSubmit }) {
  const [name, setName] = useState('')
  const [nim, setNim] = useState('')
  const [error, setError] = useState('')
  const [saving, setSaving] = useState(false)
  const nameRef = useRef(null)

  useEffect(() => {
    nameRef.current?.focus()
  }, [])

  useEffect(() => {
    function handleKeyDown(event) {
      if (event.key === 'Escape') onClose()
    }
    document.addEventListener('keydown', handleKeyDown)
    return () => document.removeEventListener('keydown', handleKeyDown)
  }, [onClose])

  async function handleSubmit(event) {
    event.preventDefault()
    const trimmedName = name.trim()
    const trimmedNim = nim.trim()

    if (!trimmedName) {
      setError('Nama wajib diisi.')
      return
    }
    if (!/^(?:\d{6,20}|-)$/.test(trimmedNim)) {
      setError('NIM harus 6-20 digit angka, atau "-" bila belum ada.')
      return
    }
    if (existingNims.includes(trimmedNim)) {
      setError('NIM sudah terdaftar.')
      return
    }

    setError('')
    setSaving(true)
    try {
      await onSubmit({ name: trimmedName, nim: trimmedNim })
      onClose()
    } catch {
      setError('Gagal menyimpan mahasiswa. Coba lagi.')
    } finally {
      setSaving(false)
    }
  }

  return (
    <div
      className="modal-backdrop"
      role="presentation"
      onMouseDown={(event) => {
        if (event.target === event.currentTarget) onClose()
      }}
    >
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="enroll-title">
        <div className="modal__head">
          <h2 id="enroll-title">Tambah Mahasiswa</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Tutup dialog">
            <Icon name="close" size={20} />
          </button>
        </div>

        <form className="form" onSubmit={handleSubmit}>
          <label className="field">
            <span className="field__label">Kode subjek</span>
            <input className="field__input" value={nextCode} readOnly />
          </label>

          <label className="field">
            <span className="field__label">Nama lengkap</span>
            <input
              ref={nameRef}
              className="field__input"
              value={name}
              onChange={(event) => setName(event.target.value)}
              autoComplete="off"
            />
          </label>

          <label className="field">
            <span className="field__label">NIM</span>
            <input
              className="field__input"
              value={nim}
              onChange={(event) =>
                setNim(event.target.value.replace(/[^\d-]/g, '').slice(0, 20))
              }
              inputMode="numeric"
              autoComplete="off"
            />
          </label>

          <p className="form__hint">
            Kode subjek dibuat otomatis. Foto enrollment dapat diunggah setelah mahasiswa
            ditambahkan.
          </p>

          {error ? (
            <p className="form__error" role="alert">
              {error}
            </p>
          ) : null}

          <div className="modal__actions">
            <button type="button" className="btn btn--surface" onClick={onClose}>
              Batal
            </button>
            <button type="submit" className="btn btn--primary btn--sm" disabled={saving}>
              {saving ? 'Menyimpan…' : 'Simpan Mahasiswa'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
