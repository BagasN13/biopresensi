# BioPresensi — Backend Flask

Backend Python untuk PRD *Aplikasi Absensi Kelas Berbasis Scan Wajah*.
Mencakup kamera, deteksi/embedding wajah, pencocokan 1:N, absensi, enrollment,
rekap CSV, skrip evaluasi, dan penyajian frontend React yang sudah terintegrasi.

## Stack dan keputusan

- **Python 3.11 + Flask 3.1.3**, sesuai PRD bagian 16. Ini menyimpang dari default
  Laravel di `AGENT.md` karena pipeline wajah membutuhkan OpenCV/Python (YuNet + SFace).
  Keputusan ini mengikuti PRD dan permintaan pengguna.
- **OpenCV 4.12** (`FaceDetectorYN`, `FaceRecognizerSF`), **NumPy**, **MySQL/MariaDB** (XAMPP) atau **SQLite**.
- Tidak memakai PyTorch/TensorFlow/dlib, tidak memakai CORS terbuka.
- `pip freeze` dikunci di `requirements.txt`.

## Menjalankan

```powershell
cd backend
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
Copy-Item .env.example .env   # sesuaikan CAMERA_INDEX
.\.venv\Scripts\python.exe app.py
```

Server hanya mendengarkan `http://127.0.0.1:5000` dan sekaligus menyajikan
`frontend/dist`, jadi satu perintah sudah menjalankan aplikasi lengkap. Alternatif
satu klik di Windows: `run.bat` di akar proyek (memasang venv/dependensi dan
membangun frontend bila belum ada).

Model wajah harus ada di `backend/models/` (lihat `models/README.md`). Checksum
SHA-256 diverifikasi saat startup.

## Database (MySQL XAMPP / SQLite)

`DB_ENGINE` memilih backend database:

```ini
DB_ENGINE=mysql        # XAMPP/MariaDB; bisa juga "sqlite"
DB_HOST=127.0.0.1
DB_PORT=3306
DB_NAME=biopresensi
DB_USER=root
DB_PASSWORD=
```

Database `biopresensi` dan tabelnya dibuat otomatis saat server mulai. Untuk
menjalankan migrasi secara eksplisit:

```powershell
.\.venv\Scripts\python.exe migrate.py
.\.venv\Scripts\python.exe migrate.py --status
```

Migrasi ada di `migrations/` dan dicatat di tabel `schema_migrations`.

| Tabel | Kolom penting |
| --- | --- |
| `students` | `id` (`S01` atau `ID-59`, maks. 16 karakter), `name`, `nim` UNIQUE, `program`, `note`, `created_at` |
| `photos` | `id`, `student_id` FK, `filename`, `sha256`, `created_at`; unik per mahasiswa+hash |
| `embeddings` | `id`, `photo_id` FK, `model`, `dim`, `vector` BLOB (float32 512 byte) |
| `sessions` | `id` (`SESI-01`…), metadata sesi, `threshold`, `start_at`, `end_at` |
| `attendance` | `id`, `session_id` FK, `student_id` FK, `recorded_at`, `score`, `method`; unik per sesi+mahasiswa |
| `schema_migrations` | `version`, `applied_at` |

Timestamp MySQL memakai `DATETIME` lokal dan dikembalikan API sebagai ISO-8601
dengan offset (`+07:00`) agar kontrak frontend tidak berubah. Foto enrollment
tetap berupa berkas di `data/enrollments/`; database hanya menyimpan metadata
dan vektor.

Kamera: `CAMERA_INDEX` mengikuti urutan OpenCV/DirectShow di laptop. Di mesin
pengembangan webcam laptop (`ACER HD User Facing`) ada di index `0`; DroidCam
muncul sebagai `DroidCam Source 2/3` pada index lain. Bila kamera tidak
tersedia, API tetap hidup dan stream menampilkan "Kamera tidak aktif".

Index kamera dapat diganti dari UI. Backend memindai index 0-4 di background
(`GET /api/cameras`) dan `PATCH /api/camera` memindahkan thread kamera ke index
yang dipilih tanpa restart server.

OpenCV sendiri tidak memberi nama perangkat, jadi nama diambil lewat enumerasi
DirectShow dengan `pygrabber` (Windows). Endpoint mengembalikan `name`, `label`,
dan `source` (`webcam`, `droidcam`, `virtual`). DroidCam dikenali dari nama
perangkat, sehingga UI dapat menandainya secara eksplisit. Bila `pygrabber`
tidak tersedia, label jatuh kembali ke `Kamera N` beserta resolusi.

## Struktur

| Berkas | Fungsi |
| --- | --- |
| `app.py` | Flask app, route API, validasi unggah, CSV, security headers, serve `frontend/dist` |
| `config.py` | Konfigurasi `.env`, path, parameter kamera dan pipeline |
| `db.py` | Implementasi SQLite, seed 10 mahasiswa, sesi, presensi, enrollment |
| `db_mysql.py` | Implementasi MySQL dengan antarmuka yang sama |
| `migrate.py` | CLI migrasi MySQL (`001_init.sql` dan seterusnya) |
| `migrations/` | Berkas SQL migrasi |
| `face_pipeline.py` | YuNet, quality check, alignCrop + embedding SFace 128-D |
| `matcher.py` | Cache galeri embedding dan cosine similarity 1:N |
| `camera.py` | Thread kamera, reconnect, anotasi kotak, MJPEG |
| `evaluate.py` | Rank-1/CMC, FAR/FRR/EER, per kondisi, ablation HOG/LBP |
| `models/` | Model ONNX (tidak di-commit) |
| `data/` | SQLite fallback + foto enrollment (tidak di-commit) |

## API

| Metode | Path | Keterangan |
| --- | --- | --- |
| GET | `/api/health` | Status server, pipeline, kamera |
| GET | `/api/app-data` | Bootstrap: sesi, mahasiswa, presensi, evaluasi |
| GET | `/api/students` | Daftar mahasiswa + jumlah foto |
| POST | `/api/students` | `{id?, name, nim, program?, note?}`; ID dibuat otomatis bila kosong |
| GET | `/api/students/{id}` | Detail mahasiswa |
| PATCH | `/api/students/{id}` | Ubah `{id?, name?, nim?, note?}`; foto & presensi ikut pindah bila ID berubah |
| POST | `/api/students/{id}/photo` | Multipart `file`; tambah foto enrollment, nama berkas bebas |
| PUT | `/api/students/{id}/photo` | Multipart `file`; ganti seluruh foto enrollment mahasiswa |
| POST | `/api/students/import` | Multipart `file` `.xlsx`; sinkronkan daftar kelas berdasarkan NIM |
| POST | `/api/students/{id}/enroll` | Multipart `file`; nama wajib `S01_kondisi_variasi_1.jpg` atau `ID-59_...` |
| GET | `/api/sessions` | Daftar sesi |
| POST | `/api/sessions` | Buka sesi baru |
| GET | `/api/sessions/{id}` | Detail sesi |
| POST | `/api/sessions/{id}/open` | Buka kembali sesi |
| POST | `/api/sessions/{id}/close` | Tutup sesi dan hentikan kamera |
| PATCH | `/api/sessions/{id}` | Ubah threshold `{threshold}` |
| GET | `/api/sessions/{id}/attendance` | Daftar hadir |
| POST | `/api/sessions/{id}/attendance` | Koreksi manual `{student_id, status}` |
| PATCH | `/api/sessions/{id}/attendance/{student_id}` | Koreksi manual per mahasiswa |
| PATCH | `/api/attendance/{id}` | Koreksi berdasarkan id presensi |
| GET | `/api/sessions/{id}/export.csv` | Ekspor rekap |
| GET | `/api/cameras` | Daftar index kamera yang bisa dibuka + resolusi |
| PATCH | `/api/camera` | Pindah kamera `{index}` |
| GET | `/api/camera/stream` | MJPEG dengan kotak dan label |
| GET | `/api/camera/status` | Status kamera dan galeri |
| GET | `/api/evaluation` | Laporan evaluasi terakhir |

Database di-seed dengan 10 mahasiswa dan satu sesi tertutup (`SESI-01`) agar UI
punya konteks awal. Kamera baru aktif saat sesi dibuka. Setelah **Impor Excel**,
daftar seed diganti oleh data kelas; impor berikutnya memperbarui baris yang sama
(dicocokkan lewat NIM) dan menghapus mahasiswa yang tidak ada di berkas.

## Enrollment

- Ekstensi dan isi harus JPEG (magic bytes diperiksa), minimal 640×480.
- `POST /api/students/{id}/photo` menerima nama berkas bebas dan menyimpan nama
  acak di server; `PUT` pada path yang sama mengganti seluruh foto lama.
- `POST /api/students/{id}/enroll` tetap tersedia untuk dataset evaluasi dan
  mewajibkan nama `^[A-Za-z0-9-]{1,16}_[a-z]+_[a-z]+_[12]\.jpg$` dengan kode
  subjek yang cocok.
- Harus tepat satu wajah, lolos cek blur/kecerahan/ukuran.
- Foto disimpan ulang tanpa EXIF dengan nama acak di `data/enrollments/<id>/`;
  path internal tidak dikembalikan API.
- Duplikat foto (SHA-256 sama) ditolak untuk penambahan; penggantian foto selalu
  menghapus foto lama lebih dulu.
- Saat ID mahasiswa diubah, folder foto dan baris `photos`/`attendance`
  dipindahkan ke ID baru; galeri dikosongkan cache-nya.

## Evaluasi

```powershell
.\.venv\Scripts\python.exe evaluate.py --dataset ..\dataset --unknown S09,S10
```

Protokol: galeri = pengulangan `1` (kecuali subjek unknown), probe = pengulangan
`2`. Laporan ditulis ke `data/evaluation.json` dan langsung dibaca endpoint
`/api/evaluation`. Metrik: Rank-1, CMC, FAR/FRR/EER, misidentification, per kondisi,
dan ablation SFace vs HOG vs LBP. Dataset 280 foto belum tersedia di repositori.

## Pengujian

```powershell
.\.venv\Scripts\python.exe -m unittest discover -s tests -v
```

12 tes API lulus (bootstrap, sesi, mahasiswa, threshold, presensi manual, CSV,
validasi enrollment, evaluasi kosong, PATCH mahasiswa yang memindahkan
ID/foto/presensi, penggantian foto, dan impor Excel idempoten). Kamera asli juga
diuji terpisah: index 0
terhubung pada 1280×720, frame MJPEG dihasilkan, dan perpindahan index berjalan.
`pip-audit -r requirements.txt`: tidak ada kerentanan yang diketahui.

Alur enrollment → galeri → pengenalan → presensi juga diuji dengan database
sementara: unggah foto (Lena), galeri terisi, `_recognize` mencatat kehadiran
`Otomatis`, dan pemindaian ulang tidak membuat baris ganda. Frontend produksi dan
dev (proxy Vite) diuji di Edge headless.

## Batasan

- **Login dosen (F-09) belum dibuat**; API hanya bind ke `127.0.0.1` dan tidak
  membuka CORS. Jangan mengekspos server ke jaringan tanpa menambahkan login,
  cookie HttpOnly, dan proteksi CSRF.
- Pengenalan wajah baru berfungsi setelah mahasiswa memiliki foto enrollment.
  Repositori ini belum berisi foto mahasiswa, jadi galeri awalnya kosong.
- PAD/anti-spoofing dan metrik evaluasi nyata menunggu dataset 280 foto.
- Kamera dan pipeline memakai satu proses server; belum ada antrean multi-kamera.
