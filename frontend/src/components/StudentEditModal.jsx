import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'

const ID_PATTERN = /^(?=.*[A-Za-z0-9])[A-Za-z0-9-]{1,16}$/
const NIM_PATTERN = /^(?:\d{6,20}|-)$/

export default function StudentEditModal({
  student,
  students,
  onClose,
  onSubmit,
}) {
  const [id, setId] = useState(student.id)
  const [name, setName] = useState(student.name)
  const [nim, setNim] = useState(student.nim)
  const [photo, setPhoto] = useState(null)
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

  function handlePhoto(event) {
    const file = event.target.files?.[0] ?? null
    if (!file) {
      setPhoto(null)
      return
    }
    if (!/^image\/jpeg$/.test(file.type)) {
      setError('Foto harus berformat JPG/JPEG.')
      event.target.value = ''
      return
    }
    if (file.size > 5 * 1024 * 1024) {
      setError('Ukuran foto maksimal 5 MB.')
      event.target.value = ''
      return
    }
    setError('')
    setPhoto(file)
  }

  async function handleSubmit(event) {
    event.preventDefault()
    const trimmedId = id.trim().toUpperCase()
    const trimmedName = name.trim()
    const trimmedNim = nim.trim()

    if (!ID_PATTERN.test(trimmedId)) {
      setError('ID 1-16 karakter: huruf, angka, atau tanda hubung.')
      return
    }
    if (!trimmedName) {
      setError('Nama wajib diisi.')
      return
    }
    if (!NIM_PATTERN.test(trimmedNim)) {
      setError('NIM harus 6-20 digit angka, atau "-" bila belum ada.')
      return
    }
    if (students.some((item) => item.id === trimmedId && item.id !== student.id)) {
      setError('ID sudah dipakai mahasiswa lain.')
      return
    }
    if (students.some((item) => item.nim === trimmedNim && item.id !== student.id)) {
      setError('NIM sudah terdaftar.')
      return
    }

    setError('')
    setSaving(true)
    try {
      await onSubmit({
        id: trimmedId,
        name: trimmedName,
        nim: trimmedNim,
        photo,
      })
      onClose()
    } catch (submitError) {
      setError(submitError.message || 'Gagal menyimpan perubahan.')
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
      <div className="modal" role="dialog" aria-modal="true" aria-labelledby="edit-title">
        <div className="modal__head">
          <h2 id="edit-title">Edit Mahasiswa</h2>
          <button type="button" className="icon-btn" onClick={onClose} aria-label="Tutup dialog">
            <Icon name="close" size={20} />
          </button>
        </div>

        <form className="form" onSubmit={handleSubmit}>
          <label className="field">
            <span className="field__label">ID subjek</span>
            <input
              className="field__input"
              value={id}
              onChange={(event) => setId(event.target.value.toUpperCase())}
              maxLength={16}
              autoComplete="off"
            />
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
              onChange={(event) => setNim(event.target.value)}
              inputMode="numeric"
              autoComplete="off"
            />
          </label>

          <label className="field">
            <span className="field__label">Foto pengganti (opsional)</span>
            <input
              type="file"
              accept=".jpg,image/jpeg"
              className="field__file"
              onChange={handlePhoto}
            />
          </label>

          <p className="form__hint">
            {photo
              ? `Foto baru: ${photo.name}. Foto enrollment lama akan diganti.`
              : 'Kosongkan bila foto tidak ingin diganti.'}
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
              {saving ? 'Menyimpan…' : 'Simpan Perubahan'}
            </button>
          </div>
        </form>
      </div>
    </div>
  )
}
