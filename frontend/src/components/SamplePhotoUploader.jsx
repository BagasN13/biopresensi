import { useEffect, useRef, useState } from 'react'
import Icon from './Icon'

const DEFAULT_SLOTS = 10
const MAX_BATCH_PHOTOS = 25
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
  const assignSeqRef = useRef(0)
  const inputRefs = useRef({})
  const bulkInputRef = useRef(null)
  const slotsRef = useRef([])
  const queueRef = useRef([])
  const processingQueueRef = useRef(false)
  const mountedRef = useRef(false)
  const studentIdRef = useRef(student?.id ?? null)
  const [slots, setSlots] = useState(() => {
    const initial = makeSlots(DEFAULT_SLOTS)
    slotsRef.current = initial
    return initial
  })
  const [dragKey, setDragKey] = useState(null)
  const [dragOverBulk, setDragOverBulk] = useState(false)
  const [notice, setNotice] = useState('')
  const [saving, setSaving] = useState(false)
  const [report, setReport] = useState(null)

  function nextKey() {
    keySeq.current += 1
    return `slot-${keySeq.current}`
  }

  function makeEmpty() {
    return {
      key: nextKey(),
      token: 0,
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

  function commitSlots(updater) {
    const next = typeof updater === 'function' ? updater(slotsRef.current) : updater
    slotsRef.current = next
    setSlots(next)
  }

  useEffect(() => {
    mountedRef.current = true
    return () => {
      mountedRef.current = false
      queueRef.current = []
      slotsRef.current.forEach(revoke)
    }
  }, [])

  // Ganti mahasiswa: mulai lagi dari 10 field kosong.
  useEffect(() => {
    studentIdRef.current = student?.id ?? null
    queueRef.current = []
    setReport(null)
    setNotice('')
    setSaving(false)
    setDragOverBulk(false)
    setDragKey(null)
    slotsRef.current.forEach(revoke)
    commitSlots(makeSlots(DEFAULT_SLOTS))
  }, [student?.id])

  function patchSlot(key, patch) {
    commitSlots((previous) =>
      previous.map((slot) => (slot.key === key ? { ...slot, ...patch } : slot)),
    )
  }

  function isCurrentAssignment(key, token, studentId) {
    return (
      mountedRef.current &&
      studentIdRef.current === studentId &&
      slotsRef.current.some((slot) => slot.key === key && slot.token === token)
    )
  }

  async function validateTask({ key, token, studentId, file }) {
    if (!isCurrentAssignment(key, token, studentId)) return
    patchSlot(key, { message: 'Memeriksa wajah dengan YuNet…' })

    const invalid = (message, kind = 'invalid_file', extra = {}) => {
      if (!isCurrentAssignment(key, token, studentId)) return
      patchSlot(key, { ...extra, status: 'invalid', kind, message })
    }

    if (!/^image\/jpeg$/.test(file.type) && !/\.jpe?g$/i.test(file.name)) {
      invalid('Berkas harus berformat JPG/JPEG.')
      return
    }
    if (file.size > MAX_FILE_BYTES) {
      invalid('Ukuran berkas maksimal 5 MB.', 'too_large')
      return
    }

    const hash = await sha256(file)
    if (!isCurrentAssignment(key, token, studentId)) return
    if (hash) {
      const duplicate = slotsRef.current.some(
        (slot) => slot.key !== key && slot.file && slot.hash === hash,
      )
      if (duplicate) {
        invalid('Foto duplikat dengan sampel lain pada kumpulan ini.', 'duplicate', { hash })
        return
      }
      patchSlot(key, { hash })
    }

    let size
    try {
      size = await readImageSize(file)
    } catch {
      invalid('Berkas gambar tidak dapat dibaca.')
      return
    }
    if (!isCurrentAssignment(key, token, studentId)) return
    if (size.width < MIN_WIDTH || size.height < MIN_HEIGHT) {
      invalid(
        `Resolusi minimal ${MIN_WIDTH}×${MIN_HEIGHT} piksel (berkas ini ${size.width}×${size.height}).`,
        'too_small',
        { width: size.width, height: size.height, hash },
      )
      return
    }

    try {
      const result = await onValidatePhoto(studentId, file)
      if (!isCurrentAssignment(key, token, studentId)) return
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
      if (!isCurrentAssignment(key, token, studentId)) return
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

  async function drainValidationQueue() {
    if (processingQueueRef.current) return
    processingQueueRef.current = true
    try {
      while (queueRef.current.length > 0) {
        const task = queueRef.current.shift()
        await validateTask(task)
      }
    } finally {
      processingQueueRef.current = false
      if (queueRef.current.length > 0 && mountedRef.current) {
        drainValidationQueue()
      }
    }
  }

  function enqueueValidations(tasks) {
    if (!tasks.length) return
    queueRef.current.push(...tasks)
    if (!processingQueueRef.current) {
      drainValidationQueue()
    }
  }

  function assignFiles(fileList, startKey = null) {
    if (saving || !student) return
    const incoming = Array.from(fileList || []).filter(Boolean)
    if (!incoming.length) return

    const current = slotsRef.current
    const startIndex = startKey ? current.findIndex((slot) => slot.key === startKey) : -1
    const replacing = startIndex >= 0 && Boolean(current[startIndex].file)
    const filledCount = current.filter((slot) => slot.file).length
    const capacity = Math.max(0, MAX_BATCH_PHOTOS - (filledCount - (replacing ? 1 : 0)))

    if (capacity === 0) {
      setNotice(
        `Batas maksimal ${MAX_BATCH_PHOTOS} foto per unggahan sudah tercapai. Hapus foto terlebih dahulu untuk menambah.`,
      )
      return
    }

    const accepted = incoming.slice(0, capacity)
    const skipped = incoming.length - accepted.length

    const targetIndices = []
    const seen = new Set()
    const addTarget = (idx) => {
      if (idx >= 0 && !seen.has(idx)) {
        seen.add(idx)
        targetIndices.push(idx)
      }
    }

    if (startIndex >= 0) addTarget(startIndex)
    const begin = startIndex >= 0 ? startIndex + 1 : 0
    for (let i = begin; i < current.length; i += 1) {
      if (!current[i].file) addTarget(i)
    }
    for (let i = 0; i < begin; i += 1) {
      if (!current[i].file) addTarget(i)
    }

    const nextSlots = [...current]
    while (targetIndices.length < accepted.length && nextSlots.length < MAX_BATCH_PHOTOS) {
      const idx = nextSlots.length
      nextSlots.push(makeEmpty())
      addTarget(idx)
    }

    const tasks = []
    accepted.forEach((file, i) => {
      const targetIndex = targetIndices[i]
      if (targetIndex == null) return
      const previous = nextSlots[targetIndex]
      revoke(previous)
      assignSeqRef.current += 1
      const token = assignSeqRef.current
      nextSlots[targetIndex] = {
        ...previous,
        token,
        file,
        preview: URL.createObjectURL(file),
        status: 'checking',
        kind: null,
        message: 'Menunggu pemeriksaan wajah dengan YuNet…',
        faceScore: null,
        width: null,
        height: null,
        hash: null,
      }
      tasks.push({ key: previous.key, token, studentId: student.id, file })
    })

    commitSlots(nextSlots)
    setReport(null)
    setNotice(
      skipped > 0
        ? `Maksimal ${MAX_BATCH_PHOTOS} foto per unggahan. ${accepted.length} foto ditambahkan; ${skipped} foto lainnya tidak dimasukkan.`
        : '',
    )
    enqueueValidations(tasks)
  }

  function removeSlot(key) {
    if (saving) return
    const slot = slotsRef.current.find((item) => item.key === key)
    revoke(slot)
    delete inputRefs.current[key]
    setNotice('')
    commitSlots((previous) =>
      previous.length > 1 ? previous.filter((item) => item.key !== key) : previous,
    )
  }

  function addSlotAfter(key) {
    if (saving || slotsRef.current.length >= MAX_BATCH_PHOTOS) return
    const empty = makeEmpty()
    commitSlots((previous) => {
      if (previous.length >= MAX_BATCH_PHOTOS) return previous
      const index = previous.findIndex((slot) => slot.key === key)
      if (index < 0) return [...previous, empty]
      return [...previous.slice(0, index + 1), empty, ...previous.slice(index + 1)]
    })
  }

  function openPicker(key) {
    if (saving) return
    inputRefs.current[key]?.click()
  }

  function openBulkPicker() {
    if (saving || filled.length >= MAX_BATCH_PHOTOS) return
    bulkInputRef.current?.click()
  }

  function handleSlotDrop(event, key) {
    event.preventDefault()
    event.stopPropagation()
    setDragKey(null)
    setDragOverBulk(false)
    assignFiles(event.dataTransfer.files, key)
  }

  function handleBulkDragOver(event) {
    event.preventDefault()
    if (!saving) setDragOverBulk(true)
  }

  function handleBulkDragLeave(event) {
    if (!event.currentTarget.contains(event.relatedTarget)) {
      setDragOverBulk(false)
    }
  }

  function handleBulkDrop(event) {
    event.preventDefault()
    event.stopPropagation()
    setDragOverBulk(false)
    setDragKey(null)
    assignFiles(event.dataTransfer.files)
  }

  const filled = slots.filter((slot) => slot.file)
  const checking = filled.filter((slot) => slot.status === 'checking').length
  const invalidFilled = filled.filter((slot) => slot.status === 'invalid').length
  const validFilled = filled.filter((slot) => slot.status === 'valid')
  const canSave =
    validFilled.length > 0 &&
    validFilled.length <= MAX_BATCH_PHOTOS &&
    checking === 0 &&
    invalidFilled === 0 &&
    !saving

  async function handleSave() {
    if (!canSave) return
    const studentId = student.id
    const targets = validFilled
    setSaving(true)
    setNotice('')
    setReport(null)
    try {
      const data = await onEnrollPhotos(
        studentId,
        targets.map((slot) => slot.file),
      )
      if (!mountedRef.current || studentIdRef.current !== studentId) return
      queueRef.current = []
      setReport({
        valid: true,
        message:
          `Berhasil memproses ${data.saved} sampel foto untuk ${studentId}. ` +
          `Total ${data.student.photos} foto tersimpan di galeri enrollment.`,
      })
      slotsRef.current.forEach(revoke)
      commitSlots(makeSlots(DEFAULT_SLOTS))
    } catch (error) {
      if (!mountedRef.current || studentIdRef.current !== studentId) return
      setReport({ valid: false, message: error.message || 'Enrollment gagal. Coba lagi.' })
      const results = error.data?.results
      if (Array.isArray(results)) {
        results.forEach((result) => {
          const slot = targets[result.index]
          if (slot && isCurrentAssignment(slot.key, slot.token, studentId)) {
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
      if (mountedRef.current && studentIdRef.current === studentId) {
        setSaving(false)
      }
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

      <div
        className={`sample-bulk ${dragOverBulk ? 'is-dragover' : ''}`}
        onDragOver={handleBulkDragOver}
        onDragLeave={handleBulkDragLeave}
        onDrop={handleBulkDrop}
      >
        <input
          ref={bulkInputRef}
          type="file"
          accept=".jpg,.jpeg,image/jpeg"
          multiple
          className="sr-only"
          aria-label="Pilih beberapa foto sampel sekaligus"
          onChange={(event) => {
            assignFiles(event.target.files)
            event.target.value = ''
          }}
        />
        <div className="sample-bulk__text">
          <strong>Unggah banyak foto sekaligus</strong>
          <span>
            Tarik beberapa foto ke sini atau pilih sekaligus (maks. {MAX_BATCH_PHOTOS} foto)
          </span>
        </div>
        <button
          type="button"
          className="btn btn--surface sample-bulk__btn"
          onClick={openBulkPicker}
          disabled={saving || filled.length >= MAX_BATCH_PHOTOS}
        >
          <Icon name="photo_library" size={16} />
          Pilih Banyak Foto
        </button>
      </div>

      {notice ? (
        <p className="sample-hint sample-hint--error" role="status">
          {notice}
        </p>
      ) : null}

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
                  slot.file
                    ? 'Klik untuk mengganti atau tarik beberapa foto'
                    : 'Klik atau tarik foto sampel (bisa lebih dari satu)'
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
                  if (!saving) setDragKey(slot.key)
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
                  multiple
                  className="sr-only"
                  aria-label={`Pilih foto Sampel Foto ${index + 1}`}
                  onChange={(event) => {
                    assignFiles(event.target.files, slot.key)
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
                      : 'Klik atau tarik foto (bisa banyak)'}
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
                  disabled={saving || slots.length >= MAX_BATCH_PHOTOS}
                  aria-label={`Tambah sampel foto setelah Sampel Foto ${index + 1}`}
                  title={
                    slots.length >= MAX_BATCH_PHOTOS
                      ? 'Batas maksimal 25 sampel per unggahan'
                      : 'Tambah sampel foto di bawah field ini'
                  }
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
        <p className="sample-hint">
          JPEG min. 640×480 · maks. 5 MB/foto · maks. {MAX_BATCH_PHOTOS} foto/unggahan · duplikat
          ditolak
        </p>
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
