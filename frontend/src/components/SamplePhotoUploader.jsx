import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'

const DEFAULT_SLOTS = 10
const MAX_FILE_BYTES = 5 * 1024 * 1024
const MIN_WIDTH = 640
const MIN_HEIGHT = 480

const KIND_LABELS = {
  valid: 'Wajah terdeteksi',
  no_face: 'Wajah tidak terdeteksi',
  multiple_faces: 'Lebih dari satu wajah',
  quality: 'Kualitas foto kurang',
  duplicate: 'Foto duplikat',
  too_small: 'Resolusi terlalu kecil',
  too_large: 'Ukuran terlalu besar',
  invalid_file: 'Berkas tidak valid',
  pipeline_unavailable: 'Model wajah tidak tersedia',
}

function formatSize(bytes) {
  if (!bytes && bytes !== 0) return '-'
  if (bytes < 1024) return `${bytes} B`
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(0)} KB`
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`
}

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

async function sha256(file) {
  try {
    const buffer = await file.arrayBuffer()
    const digest = await crypto.subtle.digest('SHA-256', buffer)
    return [...new Uint8Array(digest)].map((byte) => byte.toString(16).padStart(2, '0')).join('')
  } catch {
    return null
  }
}

export default function SamplePhotoUploader({ student, onValidatePhoto, onEnrollPhotos }) {
  const keySeq = useRef(0)
  const inputRefs = useRef({})
  const slotsRef = useRef([])
  const [slots, setSlots] = useState(() => makeSlots(DEFAULT_SLOTS))
  const [dragKey, setDragKey] = useState(null)
  const [saving, setSaving] = useState(false)
  const [report, setReport] = useState(null)

  function nextKey() {
    keySeq.current += 1
    return `slot-${keySeq.current}`
  }

  function makeEmpty() {
    return {
      key: nextKey(),
      file: null,
      preview: null,
      status: 'empty',
      kind: null,
      message: '',
      faceScore: null,
      width: null,
      height: null,
      hash: null,
    }
  }

  function makeSlots(count) {
    return Array.from({ length: count }, () => makeEmpty())
  }

  function revoke(slot) {
    if (slot?.preview) URL.revokeObjectURL(slot.preview)
  }

  useEffect(() => {
    slotsRef.current = slots
  }, [slots])

  useEffect(
    () => () => {
      slotsRef.current.forEach(revoke)
    },
    [],
  )

  // Ganti mahasiswa: mulai lagi dari 10 field kosong.
  useEffect(() => {
    setReport(null)
    setSaving(false)
    setSlots((previous) => {
      previous.forEach(revoke)
      return makeSlots(DEFAULT_SLOTS)
    })
  }, [student?.id])

  function patchSlot(key, patch) {
    setSlots((previous) =>
      previous.map((slot) => (slot.key === key ? { ...slot, ...patch } : slot)),
    )
  }

  async function assignFile(key, file) {
    if (!file) return
    const previous = slotsRef.current.find((slot) => slot.key === key)
    if (previous?.preview) URL.revokeObjectURL(previous.preview)
    patchSlot(key, {
      file,
      preview: URL.createObjectURL(file),
      status: 'checking',
      kind: null,
      message: 'Memeriksa wajah dengan YuNet…',
      faceScore: null,
      width: null,
      height: null,
      hash: null,
    })
    setReport(null)

    const invalid = (message, kind = 'invalid_file') =>
      patchSlot(key, { status: 'invalid', kind, message })

    if (!/^image\/jpeg$/.test(file.type) && !/\.jpe?g$/i.test(file.name)) {
      invalid('Berkas harus berformat JPG/JPEG.')
      return
    }
    if (file.size > MAX_FILE_BYTES) {
      invalid('Ukuran berkas maksimal 5 MB.', 'too_large')
      return
    }

    const hash = await sha256(file)
    if (hash) {
      const duplicate = slotsRef.current.some(
        (slot) => slot.key !== key && slot.file && slot.hash === hash,
      )
      if (duplicate) {
        patchSlot(key, { hash })
        invalid('Foto duplikat dengan sampel lain pada kumpulan ini.', 'duplicate')
        return
      }
    }

    let size
    try {
      size = await readImageSize(file)
    } catch {
      invalid('Berkas gambar tidak dapat dibaca.')
      return
    }
    if (size.width < MIN_WIDTH || size.height < MIN_HEIGHT) {
      patchSlot(key, { width: size.width, height: size.height, hash })
      invalid(
        `Resolusi minimal ${MIN_WIDTH}×${MIN_HEIGHT} piksel (berkas ini ${size.width}×${size.height}).`,
        'too_small',
      )
      return
    }

    try {
      const result = await onValidatePhoto(student.id, file)
      patchSlot(key, {
        hash,
        width: result.width ?? size.width,
        height: result.height ?? size.height,
        faceScore: result.faceScore ?? null,
        status: result.valid ? 'valid' : 'invalid',
        kind: result.kind ?? (result.valid ? 'valid' : 'invalid_file'),
        message: result.message || (result.valid ? 'Wajah terdeteksi' : ''),
      })
    } catch (error) {
      patchSlot(key, {
        hash,
        width: size.width,
        height: size.height,
        status: 'invalid',
        kind: 'invalid_file',
        message: error.message || 'Validasi wajah gagal. Coba lagi.',
      })
    }
  }

  function removeSlot(key) {
    const slot = slotsRef.current.find((item) => item.key === key)
    revoke(slot)
    setSlots((previous) =>
      previous.length > 1 ? previous.filter((item) => item.key !== key) : previous,
    )
  }

  function addSlotAfter(key) {
    const empty = makeEmpty()
    setSlots((previous) => {
      const index = previous.findIndex((slot) => slot.key === key)
      if (index < 0) return [...previous, empty]
      return [...previous.slice(0, index + 1), empty, ...previous.slice(index + 1)]
    })
  }

  function openPicker(key) {
    inputRefs.current[key]?.click()
  }

  function handleSlotDrop(event, key) {
    event.preventDefault()
    event.stopPropagation()
    setDragKey(null)
    const file = event.dataTransfer.files?.[0]
    if (file) assignFile(key, file)
  }

  const filled = slots.filter((slot) => slot.file)
  const checking = filled.filter((slot) => slot.status === 'checking').length
  const invalidFilled = filled.filter((slot) => slot.status === 'invalid').length
  const validFilled = filled.filter((slot) => slot.status === 'valid')
  const canSave = validFilled.length > 0 && checking === 0 && invalidFilled === 0 && !saving

  async function handleSave() {
    if (!canSave) return
    const targets = validFilled
    setSaving(true)
    setReport(null)
    try {
      const data = await onEnrollPhotos(
        student.id,
        targets.map((slot) => slot.file),
      )
      setReport({
        valid: true,
        message:
          `Berhasil memproses ${data.saved} sampel foto untuk ${student.id}. ` +
          `Total ${data.student.photos} foto tersimpan di galeri enrollment.`,
      })
      setSlots((previous) => {
        previous.forEach(revoke)
        return makeSlots(DEFAULT_SLOTS)
      })
    } catch (error) {
      setReport({ valid: false, message: error.message || 'Enrollment gagal. Coba lagi.' })
      const results = error.data?.results
      if (Array.isArray(results)) {
        results.forEach((result) => {
          const slot = targets[result.index]
          if (slot) {
            patchSlot(slot.key, {
              status: result.valid ? 'valid' : 'invalid',
              kind: result.kind ?? null,
              message: result.message ?? '',
              faceScore: result.faceScore ?? slot.faceScore,
            })
          }
        })
      }
    } finally {
      setSaving(false)
    }
  }

  if (!student) {
    return (
      <div className="card card--border upload-card">
        <p className="empty-note">Pilih mahasiswa terlebih dahulu untuk mengunggah sampel.</p>
      </div>
    )
  }

  return (
    <div className="card card--border upload-card">
      <div className="card-head">
        <span className="card-head__title card-head__title--lg">
          <Icon name="cloud_upload" size={18} />
          Unggah Sampel Foto Mahasiswa
        </span>
        <span className="sample-count" aria-live="polite">
          <strong>
            {filled.length} dari {slots.length} sampel foto
          </strong>
          <span>
            {validFilled.length} valid · {student.photos} tersimpan untuk {student.id}
          </span>
        </span>
      </div>

      <div className="sample-list">
        {slots.map((slot, index) => {
          const statusLabel =
            slot.status === 'checking'
              ? 'Memeriksa wajah…'
              : `${KIND_LABELS[slot.kind] || 'Tidak memenuhi persyaratan'}${
                  slot.faceScore != null ? ` · ${Number(slot.faceScore).toFixed(3)}` : ''
                }`
          return (
            <div key={slot.key} className="sample-slot">
              <div
                className={`sample-row sample-row--${slot.status} ${
                  dragKey === slot.key ? 'is-dragover' : ''
                }`}
                role="button"
                tabIndex={0}
                title={
                  slot.file ? 'Klik untuk mengganti foto' : 'Klik untuk memilih foto sampel'
                }
                onClick={() => openPicker(slot.key)}
                onKeyDown={(event) => {
                  if (event.key === 'Enter' || event.key === ' ') {
                    event.preventDefault()
                    openPicker(slot.key)
                  }
                }}
                onDragOver={(event) => {
                  event.preventDefault()
                  setDragKey(slot.key)
                }}
                onDragLeave={() =>
                  setDragKey((current) => (current === slot.key ? null : current))
                }
                onDrop={(event) => handleSlotDrop(event, slot.key)}
              >
                <input
                  ref={(element) => {
                    inputRefs.current[slot.key] = element
                  }}
                  type="file"
                  accept=".jpg,.jpeg,image/jpeg"
                  className="sr-only"
                  aria-label={`Pilih foto Sampel Foto ${index + 1}`}
                  onChange={(event) => {
                    assignFile(slot.key, event.target.files?.[0])
                    event.target.value = ''
                  }}
                />

                <span className="sample-row__thumb" aria-hidden="true">
                  {slot.preview ? (
                    <img src={slot.preview} alt="" />
                  ) : (
                    <Icon name="add_photo_alternate" size={16} />
                  )}
                </span>

                <span className="sample-row__main">
                  <span className="sample-row__name" title={slot.file?.name || undefined}>
                    {slot.file ? slot.file.name : `Sampel Foto ${index + 1}`}
                  </span>
                  <span className="sample-row__sub">
                    {slot.file
                      ? `${formatSize(slot.file.size)}${
                          slot.width && slot.height ? ` · ${slot.width}×${slot.height}` : ''
                        }`
                      : 'Klik untuk memilih foto'}
                  </span>
                </span>

                {slot.file ? (
                  <span
                    className={`sample-row__status sample-row__status--${slot.status}`}
                    title={slot.message || statusLabel}
                    aria-label={statusLabel}
                  >
                    <Icon
                      name={
                        slot.status === 'valid'
                          ? 'check_circle'
                          : slot.status === 'checking'
                            ? 'progress_activity'
                            : 'cancel'
                      }
                      size={16}
                    />
                  </span>
                ) : null}

                <button
                  type="button"
                  className="sample-row__icon sample-row__icon--delete"
                  disabled={slots.length <= 1 || saving}
                  aria-label={`Hapus Sampel Foto ${index + 1}`}
                  title="Hapus field sampel ini"
                  onClick={(event) => {
                    event.stopPropagation()
                    removeSlot(slot.key)
                  }}
                >
                  <Icon name="delete" size={15} />
                </button>
                <button
                  type="button"
                  className="sample-row__icon sample-row__icon--add"
                  disabled={saving}
                  aria-label={`Tambah sampel foto setelah Sampel Foto ${index + 1}`}
                  title="Tambah sampel foto di bawah field ini"
                  onClick={(event) => {
                    event.stopPropagation()
                    addSlotAfter(slot.key)
                  }}
                >
                  <Icon name="add" size={16} />
                </button>
              </div>

              {slot.status === 'invalid' && slot.message ? (
                <span className="sample-slot__msg">{slot.message}</span>
              ) : null}
            </div>
          )
        })}
      </div>

      {report ? (
        <div className={`file-report ${report.valid ? '' : 'file-report--error'}`} role="alert">
          <span
            className={`validate-badge ${report.valid ? 'validate-badge--valid' : 'validate-badge--invalid'}`}
          >
            <Icon name={report.valid ? 'check_circle' : 'cancel'} size={14} />
            {report.valid ? 'Enrollment selesai' : 'Enrollment gagal'}
          </span>
          <span className="file-report__msg">{report.message}</span>
        </div>
      ) : null}

      {invalidFilled > 0 ? (
        <p className="sample-hint sample-hint--error">
          {invalidFilled} foto belum memenuhi syarat — perbaiki atau hapus sebelum menyimpan.
        </p>
      ) : checking > 0 ? (
        <p className="sample-hint">Menunggu validasi YuNet untuk {checking} foto…</p>
      ) : (
        <p className="sample-hint">JPEG min. 640×480 · maks. 5 MB per foto · duplikat ditolak</p>
      )}

      <button
        type="button"
        className="btn btn--primary btn--sm sample-save"
        onClick={handleSave}
        disabled={!canSave}
      >
        <Icon name="verified" size={16} />
        {saving ? 'Memproses enrollment…' : `Simpan dan Proses Enrollment (${validFilled.length})`}
      </button>
    </div>
  )
}
