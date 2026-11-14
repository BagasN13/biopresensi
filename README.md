# BioPresensi

Aplikasi absensi kelas berbasis scan wajah (open-set identification 1:N) untuk
tugas Sistem Biometrik. Frontend React + Vite, backend Python + Flask + OpenCV
(YuNet + SFace) + SQLite.

## Prasyarat

- Windows 10/11
- Python 3.11
- Node.js 20+ dan npm
- Kamera (webcam laptop atau DroidCam)
- Model ONNX di `backend/models/` (lihat `backend/models/README.md`)
- MySQL/MariaDB dari XAMPP (atau pakai SQLite dengan `DB_ENGINE=sqlite`)

## Menjalankan (satu perintah)

```powershell
.\run.bat
```

Skrip akan memakai `.venv` yang ada, memasang dependensi bila perlu, menyalin
`.env` bila belum ada, membangun frontend bila `frontend/dist` belum tersedia,
lalu menjalankan server. Buka **http://127.0.0.1:5000**.

## Menjalankan manual

Backend + frontend produksi:

```powershell
backend\.venv\Scripts\python.exe backend\app.py
```

Atau dengan mengaktifkan virtual environment lebih dulu (Command Prompt):

```bat
backend\.venv\Scripts\activate.bat
python backend\app.py
```

Setelah aktif, prompt menampilkan `(.venv)`. Untuk keluar: `deactivate`.

## Database MySQL (XAMPP)

Default `backend/.env` memakai MySQL XAMPP: `127.0.0.1:3306`, database
`biopresensi`, user `root`, tanpa password. Database dan tabel dibuat otomatis
saat server pertama kali dijalankan, atau bisa eksplisit lewat migrasi:

```powershell
backend\.venv\Scripts\python.exe backend\migrate.py          # terapkan migrasi
backend\.venv\Scripts\python.exe backend\migrate.py --status # cek tabel
```

Tabel yang dibuat:

| Tabel | Isi |
| --- | --- |
| `students` | data mahasiswa; id subjek `S01`/`ID-59` (maks. 16 karakter), NIM, program, catatan |
| `photos` | satu baris per foto enrollment (nama berkas + SHA-256 unik per mahasiswa) |
| `embeddings` | vektor SFace 128-D per foto (`BLOB`, 512 byte) |
| `sessions` | sesi kuliah; `end_at IS NULL` = sesi berjalan |
| `attendance` | kehadiran unik per sesi+mahasiswa, metode `Otomatis`/`Koreksi` |
| `schema_migrations` | catatan migrasi yang sudah diterapkan |

Migrasi SQL ada di `backend/migrations/`. Untuk kembali memakai SQLite tanpa
server, set `DB_ENGINE=sqlite` di `backend/.env`. Data SQLite lama tidak
disalin otomatis; MySQL akan mengisi 10 mahasiswa seed saat pertama dibuat.
Daftar kelas dari Excel dapat dimuat lewat tombol **Impor Excel** di halaman
Data Mahasiswa; impor menyinkronkan berdasarkan NIM sehingga foto yang sudah
diunggah tetap tersimpan.

Mode pengembangan (hot reload):

```powershell
# terminal 1
backend\.venv\Scripts\python.exe backend\app.py

# terminal 2
cd frontend
npm.cmd run dev
```

Buka `http://127.0.0.1:5173` (Vite memproksi `/api` ke Flask).

## Alur demo

1. Buka **Live Session & Scan**, pilih kamera, lalu tekan **Buka Kembali Sesi**.
2. Masuk ke **Data Mahasiswa & Enrollment**. Tombol **Impor Excel** memuat daftar
   kelas dari berkas `.xlsx` (kolom NIM, Nama Mahasiswa, ID Sesi). Tombol **Edit**
   pada kartu detail mengganti ID, nama, NIM, dan foto. Foto enrollment juga bisa
   diunggah lewat area drop dengan nama berkas bebas; foto harus memuat tepat satu
   wajah dan cukup terang/tajam.
3. Kembali ke **Live Session & Scan**. Saat wajah terdaftar terlihat kamera,
   backend mencatat kehadiran `Otomatis` dan log diperbarui tiap 2 detik.
4. **Rekap & Koreksi Dosen** untuk koreksi manual dan ekspor CSV.
5. **Laporan Evaluasi Model** menampilkan hasil `backend/evaluate.py` bila ada.

## Struktur

```
backend/            Flask API, kamera, pipeline wajah, SQLite/MySQL, evaluasi
backend/migrations/  Skema SQL MySQL (001_init.sql, 002_student_id_len.sql)
frontend/           React + Vite
run.bat             Menjalankan seluruh aplikasi
```

Data runtime ada di `backend/data/` (SQLite dan foto enrollment) atau di MySQL
`biopresensi`. Foto enrollment tetap disimpan sebagai berkas di
`backend/data/enrollments/`, sedangkan metadata dan vektornya masuk database.
Model tidak di-commit; checksum diverifikasi saat startup.

## Keamanan dan batasan

- Belum ada login dosen (F-09). Server hanya bind ke `127.0.0.1`; jangan diekspos
  ke jaringan tanpa menambahkan autentikasi.
- PAD/anti-spoofing belum ada.
- Dataset evaluasi 280 foto belum tersedia, jadi laporan evaluasi awalnya kosong.
- Nama kamera diambil dari DirectShow (mis. `ACER HD User Facing`, `DroidCam
  Source 3`). Bila enumerasi nama gagal, label jatuh kembali ke `Kamera N`.

Detail backend: `backend/README.md` · Detail frontend: `frontend/README.md`.
