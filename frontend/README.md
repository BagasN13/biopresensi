# BioPresensi — Frontend

Frontend React + Vite (JavaScript) untuk PRD *Aplikasi Absensi Kelas Berbasis Scan Wajah*.
Frontend sudah terhubung ke backend Flask di `../backend`: kamera MJPEG, presensi,
enrollment, rekap CSV, dan laporan evaluasi memakai data nyata dari SQLite.

## Menjalankan

Mode produksi (Flask menyajikan hasil build, satu alamat):

```powershell
cd backend
.\.venv\Scripts\python.exe app.py
```

Buka `http://127.0.0.1:5000`.

Mode pengembangan (hot reload, Vite memproksi `/api` ke Flask):

```powershell
# terminal 1
cd backend
.\.venv\Scripts\python.exe app.py

# terminal 2
cd frontend
npm.cmd run dev
```

Buka `http://127.0.0.1:5173`.

Pemeriksaan:

```powershell
npm.cmd run build
npm.cmd audit
```

## Integrasi API

- Semua data lewat `src/api/client.js`; tidak ada data mock tersisa.
- Sumber data adalah database backend: MySQL XAMPP (`biopresensi`) atau SQLite,
  dipilih lewat `DB_ENGINE` di `backend/.env`.
- Base URL memakai `VITE_API_BASE_URL` bila diisi, atau origin yang sama (`/api`).
- `vite.config.js` memproksi `/api` (termasuk stream MJPEG) ke `127.0.0.1:5000`.
- Sesi dibuka/ditutup lewat backend; kamera hanya menyala saat sesi berjalan.
- Pengenalan wajah dicatat backend; UI menyegarkan daftar hadir setiap 2 detik.
- Perubahan ambang cosine dikirim ke backend dengan debounce 400 ms.
- Koreksi dosen disimpan sebagai metode `Koreksi`, ekspor CSV dihasilkan backend.
- Navigasi memakai hash (`#scan`, `#students`, `#recap`, `#evaluation`) sehingga
  halaman dapat dimuat ulang atau dibagikan.

## Tampilan

- **Live Session & Scan** — status sesi dan durasi, ambang cosine, stream kamera
  beserta kotak/label dari backend, dropdown kamera hasil pemindaian backend,
  statistik kehadiran, dan log presensi.
- **Data Mahasiswa & Enrollment** — pencarian, filter, detail, tambah mahasiswa,
  edit ID/nama/NIM/foto, impor daftar kelas dari Excel, validasi resolusi, unggah
  foto sungguhan ke backend.
- **Rekap & Koreksi Dosen** — rekap per sesi, koreksi Hadir/Tidak Hadir, ekspor CSV
  dari backend.
- **Laporan Evaluasi Model** — metrik Rank-1/FAR/FRR/EER, per kondisi, dan ablation
  dari `data/evaluation.json`; menampilkan instruksi bila laporan belum ada.

## Kamera

Backend memindai index kamera yang benar-benar bisa dibuka dan mengembalikannya
lewat `/api/cameras`; dropdown menampilkan nama perangkat asli (mis.
`ACER HD User Facing`, `DroidCam Source 3`) beserta keterangan sumber dan
resolusi. Memilih kamera memanggil `PATCH /api/camera` sehingga thread kamera
backend berpindah index. Nama perangkat diambil backend lewat DirectShow
(`pygrabber`); jika tidak tersedia, label jatuh kembali ke `Kamera N`.

## Perbedaan yang disengaja dari template desain

- Avatar foto eksternal diganti inisial agar tidak bergantung pada gambar pihak ketiga.
- Label kuota diganti jumlah subjek terdaftar agar tetap benar setelah penambahan.
- Template `DesainData.html` belum memuat markup 14 skenario dan regex validator secara
  utuh; validasi nama berkas diimplementasikan di kartu unggah.
- Data evaluasi yang dulu tiruan kini dibaca dari laporan backend.

## Batasan

- Login dosen (F-09) belum dibuat; server hanya bind ke `127.0.0.1` tanpa CORS.
- Font Inter/JetBrains Mono dan ikon Material Symbols dimuat dari Google Fonts CDN.
  Saat offline, teks memakai font fallback dan ikon ligatur tidak tampil sempurna.
- Pengenalan wajah baru berfungsi setelah ada foto enrollment untuk mahasiswa.
- PAD/anti-spoofing dan dataset evaluasi 280 foto belum tersedia.

## Dependensi

`react`, `react-dom`, `vite`, `@vitejs/plugin-react`. Tidak ada UI kit, state
manager, library form, atau library ikon tambahan.
