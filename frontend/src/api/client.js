// Klien API untuk backend Flask (backend/app.py).
// Vite memproksi /api ke http://127.0.0.1:5000 pada mode dev, dan Flask
// menyajikan frontend/dist pada mode produksi sehingga origin-nya sama.
const API_BASE = (import.meta.env.VITE_API_BASE_URL ?? '').replace(/\/$/, '')

async function request(path, { method = 'GET', body, headers } = {}) {
  const options = { method, headers: { ...(headers ?? {}) } }

  if (body instanceof FormData) {
    options.body = body
  } else if (body !== undefined) {
    options.headers['Content-Type'] = 'application/json'
    options.body = JSON.stringify(body)
  }

  let response
  try {
    response = await fetch(`${API_BASE}/api${path}`, options)
  } catch {
    const error = new Error(
      'Tidak dapat terhubung ke server. Pastikan backend Flask sudah berjalan.',
    )
    error.offline = true
    throw error
  }

  if (!response.ok) {
    let message = `Permintaan gagal (${response.status}).`
    let data = null
    try {
      data = await response.json()
      if (data?.error) message = data.error
    } catch {
      // Respons bukan JSON; pakai pesan bawaan.
    }
    const error = new Error(message)
    error.status = response.status
    error.data = data
    throw error
  }

  if (response.status === 204) return null
  return response.json()
}

export function fetchAppData() {
  return request('/app-data')
}

export async function setSessionOpen(sessionId, open) {
  const data = await request(`/sessions/${sessionId}/${open ? 'open' : 'close'}`, {
    method: 'POST',
  })
  return data.session
}

export async function fetchAttendance(sessionId) {
  const data = await request(`/sessions/${sessionId}/attendance`)
  return data.attendance
}

export async function updateThreshold(sessionId, threshold) {
  const data = await request(`/sessions/${sessionId}`, {
    method: 'PATCH',
    body: { threshold },
  })
  return data.session
}

export async function correctAttendance(sessionId, studentId, status) {
  const data = await request(`/sessions/${sessionId}/attendance`, {
    method: 'POST',
    body: {
      student_id: studentId,
      status: status === 'Hadir' ? 'Hadir' : 'Absen',
    },
  })
  return data.attendance
}

export async function createStudent({ id, name, nim }) {
  const data = await request('/students', {
    method: 'POST',
    body: id ? { id, name, nim } : { name, nim },
  })
  return data.student
}

export async function updateStudent(studentId, { id, name, nim }) {
  const data = await request(`/students/${encodeURIComponent(studentId)}`, {
    method: 'PATCH',
    body: { id, name, nim },
  })
  return data.student
}

export async function enrollPhoto(studentId, file) {
  const form = new FormData()
  form.append('file', file)
  const data = await request(`/students/${studentId}/enroll`, {
    method: 'POST',
    body: form,
  })
  return data.student
}

export async function uploadStudentPhoto(studentId, file) {
  const form = new FormData()
  form.append('file', file)
  const data = await request(
    `/students/${encodeURIComponent(studentId)}/photo`,
    { method: 'POST', body: form },
  )
  return data.student
}

export async function validateStudentPhoto(studentId, file) {
  const form = new FormData()
  form.append('file', file)
  return request(`/students/${encodeURIComponent(studentId)}/photos/validate`, {
    method: 'POST',
    body: form,
  })
}

export async function enrollStudentPhotos(studentId, files) {
  const form = new FormData()
  for (const file of files) form.append('files', file)
  return request(`/students/${encodeURIComponent(studentId)}/photos/batch`, {
    method: 'POST',
    body: form,
  })
}

export async function replaceStudentPhoto(studentId, file) {
  const form = new FormData()
  form.append('file', file)
  const data = await request(
    `/students/${encodeURIComponent(studentId)}/photo`,
    { method: 'PUT', body: form },
  )
  return data.student
}

export function importStudents(file) {
  const form = new FormData()
  form.append('file', file)
  return request('/students/import', { method: 'POST', body: form })
}

export function fetchCameras() {
  return request('/cameras')
}

export function fetchCameraStatus() {
  return request('/camera/status')
}

export function selectCamera(index) {
  return request('/camera', {
    method: 'PATCH',
    body: { index },
  })
}

export async function fetchEvaluation() {
  return request('/evaluation')
}

export function recapCsvUrl(sessionId) {
  return `${API_BASE}/api/sessions/${sessionId}/export.csv`
}

export function cameraStreamUrl(sessionId, cameraIndex) {
  const params = new URLSearchParams({ session: sessionId })
  if (cameraIndex != null) params.set('camera', String(cameraIndex))
  return `${API_BASE}/api/camera/stream?${params.toString()}`
}

export function downloadRecap(sessionId) {
  const link = document.createElement('a')
  link.href = recapCsvUrl(sessionId)
  link.download = `rekap_${sessionId}.csv`
  document.body.appendChild(link)
  link.click()
  link.remove()
}
