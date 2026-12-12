# Preprocessing dan Ekstraksi Fitur Wajah pada Sistem BioPresensi

## Pendahuluan dan Dasar Pembahasan

Dokumen ini menjelaskan tahapan **preprocessing citra**, **deteksi wajah**, **ekstraksi fitur**, **enrollment**, dan **pengenalan wajah** sebagaimana benar-benar diterapkan dalam source code proyek BioPresensi. Seluruh uraian didasarkan pada implementasi aktual pada folder `backend/`, khususnya `face_pipeline.py` (pipeline YuNet–SFace), `app.py` (enrollment dan validasi), `camera.py` (akuisisi kamera real-time), `matcher.py` (pencocokan 1:N), `config.py` (parameter), serta `db_mysql.py` dan `migrations/001_init.sql` (penyimpanan MySQL).

Istilah **“eksplisit”** dalam dokumen ini berarti tahapan ditulis secara nyata oleh program BioPresensi (dapat dilihat pada source code). Istilah **“internal model”** berarti tahapan terjadi di dalam library OpenCV/model ONNX (misalnya transformasi di dalam `FaceDetectorYN.detect()` atau `FaceRecognizerSF.alignCrop()`) dan tidak terlihat rinciannya pada source code BioPresensi. Pemisahan ini penting agar laporan tidak mengklaim tahapan yang sebenarnya tidak dikerjakan program.

Contoh nilai numerik pada dokumen ini (bounding box, landmark, vektor embedding, dan skor cosine) diperoleh dari menjalankan pipeline aktual terhadap sebuah frame webcam berukuran 1280×720 piksel menggunakan OpenCV 4.12.0.88, sehingga contoh tersebut merupakan output nyata program, bukan contoh karangan.

---

## 1. Gambaran Umum Sistem

### 1.1 Teknologi dan Model yang Digunakan

Stack pengolahan citra BioPresensi adalah sebagai berikut.

| Komponen | Teknologi / berkas | Keterangan |
|---|---|---|
| Bahasa dan runtime backend | Python (Flask), `backend/requirements.txt` | Server API, kamera, pipeline wajah, dan penyajian frontend |
| Library pengolahan citra | OpenCV `opencv-python==4.12.0.88`, NumPy `numpy==2.2.6` (`backend/requirements.txt:8-9`) | Dekode citra, deteksi, alignment, ekstraksi fitur, dan anotasi |
| Model deteksi wajah | YuNet `face_detection_yunet_2023mar.onnx` | Dideteksi melalui `cv2.FaceDetectorYN` |
| Model pengenalan wajah | SFace `face_recognition_sface_2021dec.onnx` | Diekstraksi melalui `cv2.FaceRecognizerSF` |
| Database | MySQL/MariaDB (XAMPP), database `biopresensi` | Metadata foto dan vektor embedding (`BLOB`) |
| Penyimpanan foto | Berkas JPEG pada `backend/data/enrollments/<id_mahasiswa>/` | Isi foto disimpan sebagai berkas; metadata dan vektornya di database |
| Frontend | React + Vite | Halaman Data Mahasiswa & Enrollment menyediakan unggahan sampel (secara bawaan 10 field, dapat ditambah/dikurangi) |

Kedua model ONNX bersifat **pretrained** (sudah terlatih sebelumnya di luar sistem) dan diunduh satu kali dari OpenCV Zoo (lihat `backend/models/README.md:5-8`). Pada saat startup, program memverifikasi berkas model dan **checksum SHA-256**-nya di `FacePipeline.__init__` (`backend/face_pipeline.py:40-53`); program menolak menjalankan pipeline apabila checksum tidak cocok dengan nilai yang tertanam pada `MODEL_SHA256` (`backend/face_pipeline.py:9-12`):

| Berkas model | SHA-256 yang diverifikasi program |
|---|---|
| `face_detection_yunet_2023mar.onnx` (232.589 byte) | `8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4` |
| `face_recognition_sface_2021dec.onnx` (38.696.353 byte) | `0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79` |

### 1.2 Fungsi YuNet dan SFace

Kedua model memiliki peran yang berbeda dan berurutan dalam satu pipeline (`backend/face_pipeline.py:25-26`: *“YuNet detection, quality check, SFace alignment + 128-D embedding”*).

1. **YuNet — deteksi wajah dan landmark.** YuNet adalah detektor wajah ringan berbasis deep learning yang dirancang untuk kecepatan pada level milidetik [3]. Pada BioPresensi, YuNet bertugas menemukan wajah di dalam citra/frame dan menghasilkan, untuk setiap wajah, **bounding box**, **lima facial landmark** (mata kanan, mata kiri, ujung hidung, sudut mulut kanan, sudut mulut kiri), dan **skor deteksi**. Keluaran YuNet berupa larik `float32` selebar 15 kolom; format barisnya adalah $x_1, y_1, w, h, x_{re}, y_{re}, x_{le}, y_{le}, x_{nt}, y_{nt}, x_{rcm}, y_{rcm}, x_{lcm}, y_{lcm}$ ditambah skor deteksi pada kolom terakhir [1]. Program tidak mengimplementasikan jaringan YuNet sendiri; program hanya memanggil `cv2.FaceDetectorYN.create(...)` (`backend/face_pipeline.py:55-57`) dan `detector.detect(frame)` (`backend/face_pipeline.py:68`).
2. **SFace — alignment dan ekstraksi fitur.** SFace adalah model pengenalan wajah yang melatih jaringan ekstraktor dengan *sigmoid-constrained hypersphere loss*, yaitu fungsi kehilangan yang membatasi optimasi jarak intra-kelas dan antar-kelas pada manifold hypersphere menggunakan fungsi sigmoid [4]. Pada BioPresensi, SFace dipakai melalui `cv2.FaceRecognizerSF` untuk dua hal: (a) **alignCrop**, yaitu menyelaraskan dan memotong wajah berdasarkan landmark menjadi wajah yang terstandar; dan (b) **feature**, yaitu mengekstrak vektor fitur (embedding) 128 dimensi dari wajah yang telah disejajarkan (`backend/face_pipeline.py:58, 96-102`).
3. **Komponen non-model.** Program sendiri melakukan validasi berkas dan kualitas wajah (`analyze_photo`, `quality_check`), normalisasi vektor embedding (L2), pencocokan cosine 1:N (`matcher.py`), serta penyimpanan (`db_mysql.py`). Komponen-komponen inilah yang membedakan preprocessing *eksplisit* program dari proses *internal* model.

### 1.3 Alur Pengolahan Citra dari Sampel Foto hingga Pengenalan Wajah

Secara keseluruhan terdapat dua alur utama yang berbagi pipeline yang sama:

**Alur enrollment (offline, per foto yang diunggah):**

```text
Berkas JPEG dari pengguna
  → validasi format/ukuran/resolusi oleh program
  → dekode citra menjadi larik BGR (cv2.imdecode)
  → YuNet: deteksi wajah + bounding box + 5 landmark + skor deteksi
  → wajib tepat satu wajah, lalu validasi kualitas (ukuran wajah, blur, kecerahan)
  → SFace alignCrop: wajah disejajarkan dan dipotong (internal OpenCV)
  → SFace feature: vektor fitur 128-D
  → normalisasi L2 oleh program (norm = 1)
  → foto disimpan ulang sebagai JPEG (tanpa EXIF) + embedding disimpan
    sebagai BLOB pada tabel embeddings, terikat pada photos dan students
```

**Alur pengenalan (real-time, dari kamera):**

```text
Frame kamera (DirectShow) tiap interval pengenalan
  → YuNet: deteksi semua wajah + landmark
  → validasi kualitas per wajah (hanya wajah lolos yang diekstraksi)
  → SFace alignCrop + feature → embedding 128-D ternormalisasi
  → cosine similarity terhadap seluruh embedding galeri (1:N)
  → skor terbaik per mahasiswa dibandingkan dengan threshold sesi
  → bila ≥ threshold: identitas ditetapkan dan presensi dicatat Otomatis
  → bila < threshold: label UNKNOWN (open-set, tidak dipaksa cocok)
```

Kedua alur tersebut dirinci pada Bab 2–4 dan digambarkan dalam flowchart Mermaid pada Bab 5.

---

## 2. Tahapan Preprocessing

Bagian ini mengidentifikasi seluruh tahapan preprocessing yang benar-benar diterapkan. Setiap subbab menjelaskan tujuan, cara kerja, parameter, fungsi program, potongan source code, serta contoh input dan output.

### 2.1 Pembacaan Citra

**Tujuan.** Mengubah berkas foto/video menjadi larik piksel numerik yang dapat diolah OpenCV.

**Cara kerja dan fungsi program.**

- *Jalur enrollment:* berkas yang diunggah dibaca sebagai `bytes` (`upload.read()`), kemudian didekode menjadi citra berwarna dengan `cv2.imdecode(..., cv2.IMREAD_COLOR)` (`backend/app.py:554`):

```python
image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
```

  `IMREAD_COLOR` memaksa hasil dekode menjadi citra **3 kanal BGR** (`uint8`), terlepas dari kanal alfa pada berkas asal.

- *Jalur kamera:* frame dibaca dari `cv2.VideoCapture` melalui `capture.read()` (`backend/camera.py:227`) setelah kamera dibuka dengan `cv2.VideoCapture(index, cv2.CAP_DSHOW)` pada Windows (`backend/camera.py:260`).

**Contoh.** Berkas JPEG berukuran 1280×720 menghasilkan larik NumPy berbentuk `(720, 1280, 3)` bertipe `uint8` (tinggi × lebar × kanal dalam urutan BGR).

### 2.2 Validasi Format, Ukuran, dan Resolusi Citra

**Tujuan.** Menjamin hanya citra JPEG yang sah, tidak melebihi batas ukuran, dan memiliki resolusi yang memadai sebelum diproses lebih lanjut. Validasi ini dilakukan oleh program pada `analyze_photo()` (`backend/app.py:533-564`) dan merupakan gerbang pertama enrollment.

| Pemeriksaan | Cara kerja | Parameter | Lokasi |
|---|---|---|---|
| Ukuran berkas per foto | Membandingkan `len(raw)` dengan batas per berkas | Maks. `MAX_UPLOAD_MB` = 5 MB (`backend/config.py:39`, dapat diubah lewat `.env`) | `backend/app.py:543-548` |
| Format JPEG (magic byte) | Tiga byte pertama harus `FF D8 FF` | — | `backend/app.py:549-552` |
| Keterbacaan citra | `cv2.imdecode` tidak boleh menghasilkan `None` | `IMREAD_COLOR` | `backend/app.py:554-558` |
| Resolusi minimum | Lebar ≥ 640 dan tinggi ≥ 480 piksel | 640×480 piksel | `backend/app.py:559-564` |
| Batas total formulir batch | `MAX_CONTENT_LENGTH` = 5 MB × 25 berkas | `MAX_BATCH_PHOTOS = 25` (`backend/app.py:37`) | `backend/app.py:303-305` |
| Jumlah berkas batch | Maksimal 25 foto per proses enrollment | 25 | `backend/app.py:784-787` |

**Contoh.** Berkas 1280×720 dengan ukuran 207.948 byte lolos ketiga pemeriksaan. Berkas 800×600 yang memuat wajah tetapi hasil upscale kecil akan lolos pemeriksaan resolusi, tetapi kemudian dapat gagal pada validasi blur (Bab 2.11). Frontend juga melakukan pemeriksaan pendahuluan yang setara (tipe JPEG, ukuran ≤ 5 MB, dimensi ≥ 640×480) sebelum mengirim ke server, tetapi **validasi backend-lah yang bersifat mengikat**.

### 2.3 Konversi Ruang Warna

**Tujuan.** Menyediakan representasi citra yang sesuai untuk tiap keperluan (deteksi, analisis kualitas, ekstraksi fitur).

**Status penerapan: sebagian eksplisit, sebagian internal.**

- Program **tidak** melakukan konversi BGR→RGB secara eksplisit di mana pun. Citra hasil `imdecode`/`VideoCapture` tetap dalam urutan **BGR** khas OpenCV dan diteruskan apa adanya ke YuNet dan SFace, yang memang dirancang menerima masukan OpenCV tersebut.
- Konversi ruang warna yang dilakukan program secara eksplisit hanya satu: konversi crop wajah menjadi **grayscale** untuk analisis kualitas, dengan `cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)` (`backend/face_pipeline.py:85`). Hasil grayscale hanya dipakai menghitung varians Laplacian (ketajaman) dan rerata kecerahan; citra grayscale tersebut **tidak** dipakai untuk ekstraksi fitur.

**Contoh.** Crop wajah 266×376 piksel BGR dikonversi menjadi matriks grayscale 266×376, yang kemudian menghasilkan nilai blur 95,27 dan kecerahan rerata 59,88 pada pengujian (lihat Bab 2.11).

### 2.4 Resize Citra

**Status penerapan: tidak ada resize eksplisit oleh program.**

Program tidak pernah memanggil `cv2.resize` terhadap citra enrollment maupun frame kamera sebelum deteksi/ekstraksi. Yang ada hanyalah:

1. **Pengaturan ukuran input detektor** melalui `self.detector.setInputSize((width, height))` (`backend/face_pipeline.py:67`) pada setiap pemanggilan `detect()`. Ini memberi tahu YuNet ukuran citra masukan apa adanya (bukan mengubah ukuran citra oleh program). Ukuran awal `(320, 320)` pada konstruktor (`backend/face_pipeline.py:55-57`) hanya merupakan nilai awal sebelum `setInputSize` dipanggil.
2. **Standardisasi ukuran oleh `alignCrop` (internal OpenCV).** Pada pengujian dengan OpenCV 4.12.0.88, `recognizer.alignCrop(frame, face)` menghasilkan wajah sejajar berukuran **112×112 piksel, 3 kanal, `uint8`** dari citra asal 1280×720. Transformasi pengalihukuran (scaling) bila terjadi di dalam OpenCV tersebut bersifat internal dan bukan pekerjaan program.

Dengan demikian, klaim yang akurat untuk laporan adalah: *“Program tidak melakukan resize citra secara eksplisit; penyesuaian ukuran masukan jaringan ditangani oleh OpenCV di dalam pemanggilan FaceDetectorYN dan FaceRecognizerSF.”*

### 2.5 Deteksi Wajah Menggunakan YuNet

**Tujuan.** Menemukan seluruh wajah pada citra beserta posisi, landmark, dan keyakinan deteksinya.

**Cara kerja dan fungsi program.** Detektor dibuat sekali pada konstruksi pipeline:

```python
self.detector = cv2.FaceDetectorYN.create(
    str(detection_path), "", (320, 320), detection_score, 0.3, 5000
)
```

(`backend/face_pipeline.py:55-57`)

Parameternya mengikuti API resmi OpenCV: berkas model ONNX, string konfigurasi (dikosongkan `""`), ukuran input awal, **ambang skor deteksi** (`detection_score`, bawaan 0.85 dari `Config.DETECTION_SCORE` pada `backend/config.py:49`, diteruskan pada `backend/app.py:326`), **ambang NMS** 0.3, dan **top-k** 5000 [1][2]. Deteksi dilakukan pada `FacePipeline.detect()`:

```python
def detect(self, frame):
    height, width = frame.shape[:2]
    self.detector.setInputSize((width, height))
    _, faces = self.detector.detect(frame)
    if faces is None:
        return np.empty((0, 15), dtype=np.float32)
    return faces
```

(`backend/face_pipeline.py:65-71`)

Proses inferensi jaringan YuNet (ekstraksi fitur CNN, pemetaan anchor/stride, NMS) sepenuhnya internal OpenCV. Program menerima keluaran larik `float32` berukuran $N \times 15$ untuk $N$ wajah terdeteksi, atau larik kosong $(0, 15)$ bila tidak ada wajah.

**Contoh input dan output nyata.** Untuk frame 1280×720 dengan satu wajah, YuNet menghasilkan satu baris berikut (dibulatkan):

```text
[362.6078, 245.1805, 266.2035, 376.3470, 376.9021,
 401.2418, 447.3454, 391.6345, 363.7108, 469.4551,
 405.1007, 541.3889, 458.9086, 533.6080, 0.8716]
```

Kolom terakhir ($0{,}8716$) adalah skor deteksi yang dipakai program sebagai `faceScore` (misalnya `round(float(faces[0][-1]), 4)` pada `backend/app.py:592` dan `backend/face_pipeline.py:111`). Pada foto keramaian yang sama, YuNet dapat menghasilkan puluhan baris; enrollment menolaknya karena wajib tepat satu wajah (Bab 2.10/2.11).

### 2.6 Penentuan Bounding Box

**Tujuan.** Menetapkan persegi pembatas wajah yang dipakai untuk memotong crop kualitas, menggambar anotasi, dan menjadi bagian masukan alignment.

**Cara kerja.** Empat kolom pertama baris hasil YuNet adalah koordinat sudut kiri-atas $(x, y)$ serta lebar dan tinggi $(w, h)$ bounding box [1]. Program mengubahnya menjadi bilangan bulat pada `FacePipeline.quality_check()` (`backend/face_pipeline.py:74`) dan `analyze()` (`backend/face_pipeline.py:108`):

```python
x, y, width, height = (int(value) for value in face[:4])
```

Untuk analisis kualitas, bounding box **dipotong (clip) terhadap batas frame** agar tidak keluar citra (`backend/face_pipeline.py:76-81`):

```python
x1, y1 = max(0, x), max(0, y)
x2, y2 = min(frame_width, x + width), min(frame_height, y + height)
crop = frame[y1:y2, x1:x2]
```

Pada jalur kamera, bounding box yang sama dipakai untuk menggambar kotak anotasi hijau/merah/abu-abu mengikuti status wajah (`backend/camera.py:306-332`).

**Contoh.** Baris contoh pada Bab 2.5 menghasilkan bounding box $x=362$, $y=245$, $w=266$, $h=376$.

### 2.7 Deteksi Facial Landmark

**Tujuan.** Menemukan lima titik anatomis wajah sebagai acuan penyelarasan (alignment) wajah sebelum ekstraksi fitur.

**Status penerapan: dihasilkan internal oleh YuNet; diteruskan oleh program tanpa diolah lebih lanjut.**

Lima pasang koordinat pada kolom 5–14 baris hasil YuNet adalah titik mata kanan, mata kiri, ujung hidung, sudut mulut kanan, dan sudut mulut kiri [1]. Program **tidak** mengekstrak, menormalisasi, atau menggambar landmark secara eksplisit; baris wajah utuh (15 nilai) diteruskan apa adanya ke `recognizer.alignCrop(frame, face)` (`backend/face_pipeline.py:97`), yang di dalamnya landmark dipakai OpenCV sebagai titik jangkar transformasi geometri.

**Contoh.** Dari baris contoh Bab 2.5, landmark yang terbaca adalah:

| Landmark | Koordinat $(x, y)$ |
|---|---|
| Mata kanan | (376,90; 401,24) |
| Mata kiri | (447,35; 391,63) |
| Ujung hidung | (363,71; 469,46) |
| Sudut mulut kanan | (405,10; 541,39) |
| Sudut mulut kiri | (458,91; 533,61) |

### 2.8 Face Alignment

**Tujuan.** Menyelaraskan wajah (rotasi, skala, dan translasi) berdasarkan landmark, sehingga posisi mata/hidung/mulut menjadi konsisten antar-citra. Alignment mengurangi variasi pose sebelum ekstraksi fitur.

**Status penerapan: dilakukan internal oleh OpenCV melalui API `FaceRecognizerSF.alignCrop()`; program hanya memanggilnya.**

```python
def embedding(self, frame, face):
    aligned = self.recognizer.alignCrop(frame, face)
    feature = self.recognizer.feature(aligned).reshape(-1).astype(np.float32)
    ...
```

(`backend/face_pipeline.py:96-98`)

Menurut dokumentasi resmi, `alignCrop` *“menyelaraskan wajah yang terdeteksi dengan citra sumber dan memotongnya”* [2]. Rincian transformasi (misalnya estimasi transformasi kesamaan/similarity dari lima landmark ke templat kanonik) terjadi di dalam OpenCV dan tidak tampak pada source code BioPresensi.

**Contoh.** Frame 1280×720 dengan bounding box miring menghasilkan `aligned` berukuran 112×112×3 `uint8` pada pengujian — inilah masukan langsung ekstraksi fitur SFace.

### 2.9 Cropping Wajah

Terdapat **dua jenis cropping** yang berbeda dan keduanya harus dibedakan dalam laporan:

1. **Crop bounding box eksplisit oleh program** — hanya untuk analisis kualitas: `crop = frame[y1:y2, x1:x2]` (`backend/face_pipeline.py:81`) setelah clipping pada Bab 2.6. Crop ini tidak disimpan dan tidak dipakai untuk ekstraksi fitur.
2. **Crop sejajar internal OpenCV** — hasil `alignCrop` (Bab 2.8), dipakai sebagai masukan `feature()`.

Hal penting: **foto enrollment yang disimpan ke disk adalah citra penuh hasil dekode** (diekode ulang menjadi JPEG kualitas 92), bukan crop wajah dan bukan crop sejajar. Penyimpanan dilakukan pada `persist_photo()` (`backend/app.py:638-644`) dengan alasan menghapus metadata EXIF. Dengan demikian, yang disimpan database sebagai berkas adalah foto asal yang telah disanitasi, sedangkan yang disimpan sebagai representasi biometrik adalah vektor embedding hasil alignment+ekstraksi.

### 2.10 Normalisasi Citra

**Status penerapan: tidak ada normalisasi piksel secara eksplisit oleh program.**

Program tidak melakukan pembagian piksel dengan 255, pengurangan mean (mean subtraction), standardisasi per kanal, equalisasi histogram, penajaman (sharpening), atau konversi grayscale untuk masukan pengenalan. Citra wajah sejajar dari `alignCrop` diteruskan apa adanya ke `recognizer.feature()`.

Apabila OpenCV/model melakukan normalisasi di dalam jaringannya (misalnya pembentukan *blob* DNN dengan parameter tertentu), hal itu bersifat internal dan tidak dapat diklaim sebagai tahapan program BioPresensi berdasarkan source code yang ada. Normalisasi yang benar-benar diterapkan program adalah **normalisasi vektor embedding** (L2), yang dibahas pada Bab 3.4 — keduanya tidak boleh dicampuradukkan dalam laporan.

### 2.11 Validasi Kualitas Wajah

**Tujuan.** Menolak wajah yang tidak layak diekstraksi (terlalu kecil, buram, terlalu gelap/terang) sebelum enrollment maupun pengenalan.

**Cara kerja.** Fungsi `FacePipeline.quality_check(frame, face)` (`backend/face_pipeline.py:73-94`) melakukan pemeriksaan berurutan terhadap crop bounding box yang telah dikonversi ke grayscale (Bab 2.3):

```python
gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
if cv2.Laplacian(gray, cv2.CV_64F).var() < self.blur_threshold:
    return False, "buram"

brightness = float(gray.mean())
if brightness < self.brightness_min:
    return False, "terlalu_gelap"
if brightness > self.brightness_max:
    return False, "terlalu_terang"
```

| Pemeriksaan | Metode | Parameter (bawaan program) | Hasil bila gagal |
|---|---|---|---|
| Kotak degeneratif / wajah kecil | Sisi crop minimum dibandingkan ambang | `MIN_FACE_PX = 64` piksel (`backend/config.py:50`) | `wajah_terlalu_kecil` |
| Ketajaman (blur) | **Varians Laplacian** pada grayscale; nilai kecil berarti gambar buram | `BLUR_THRESHOLD = 35` (`backend/config.py:51`) | `buram` |
| Kecerahan bawah | Rerata intensitas grayscale | `BRIGHTNESS_MIN = 45` (`backend/config.py:52`) | `terlalu_gelap` |
| Kecerahan atas | Rerata intensitas grayscale | `BRIGHTNESS_MAX = 220` (`backend/config.py:53`) | `terlalu_terang` |

Parameter-parameter tersebut diteruskan dari `Config` ke konstruktor pipeline pada `backend/app.py:324-331`. Kode alasan internal (`buram`, `wajah_terlalu_kecil`, dan seterusnya) dipetakan menjadi pesan pengguna berbahasa Indonesia melalui `QUALITY_MESSAGES` (`backend/app.py:39-45`).

Pada jalur enrollment, validasi kualitas didahului syarat **tepat satu wajah**: nol wajah menghasilkan jenis kesalahan `no_face`, lebih dari satu wajah menghasilkan `multiple_faces` (`backend/app.py:566-575`).

**Contoh nyata.** Frame webcam mentah menghasilkan blur crop wajah **16,0** (di bawah ambang 35) dengan kecerahan 60,1, sehingga ditolak sebagai `buram` meskipun wajah terdeteksi. Salinan frame yang sama setelah penajaman untuk keperluan pengujian menghasilkan blur **95,27** dan kecerahan 59,88 sehingga lolos validasi. Contoh ini menunjukkan bahwa deteksi wajah yang berhasil tidak otomatis berarti wajah memenuhi syarat enrollment.

---

## 3. Tahapan Ekstraksi Fitur

### 3.1 Input Citra Setelah Preprocessing

Masukan ekstraksi fitur adalah citra wajah **sejajar** hasil `recognizer.alignCrop(frame, face)` — bukan foto penuh dan bukan crop bounding box kualitas. Fungsi programnya adalah `FacePipeline.embedding(frame, face)` (`backend/face_pipeline.py:96-102`).

### 3.2 Model ONNX yang Digunakan

Modelnya adalah `face_recognition_sface_2021dec.onnx` (SFace, Desember 2021) dari OpenCV Zoo [5], dimuat melalui:

```python
self.recognizer = cv2.FaceRecognizerSF.create(str(recognition_path), "")
```

(`backend/face_pipeline.py:58`)

String konfigurasi kedua dikosongkan `""`, mengikuti pola API resmi OpenCV [1][2]. Nama model yang disimpan ke database untuk setiap embedding adalah `"SFace 128-D cosine"` (`backend/face_pipeline.py:59`).

### 3.3 Proses Ekstraksi Fitur Menggunakan OpenCV

Satu-satunya pekerjaan program adalah memanggil API dan merapikan bentuk hasilnya:

```python
aligned = self.recognizer.alignCrop(frame, face)
feature = self.recognizer.feature(aligned).reshape(-1).astype(np.float32)
norm = float(np.linalg.norm(feature))
if norm == 0:
    return None
return feature / norm
```

(`backend/face_pipeline.py:96-102`)

Jaringan saraf SFace di dalam `feature()` (internal OpenCV) memetakan wajah sejajar 112×112 menjadi vektor fitur. Program mengubah bentuk keluaran menjadi vektor satu dimensi `float32` (`reshape(-1)`) dan mencegah pembagian dengan nol.

### 3.4 Dimensi Vektor, Contoh Nilai, dan Normalisasi Embedding

**Dimensi:** 128 dimensi (`float32`), sehingga representasi binernya tepat **512 byte** (128 × 4 byte) — sesuai kolom `embeddings.vector` bertipe `BLOB` (`backend/migrations/001_init.sql:31-43`).

**Normalisasi yang diterapkan program:** normalisasi L2 (unit length) pada `backend/face_pipeline.py:99-102`. Secara matematis, vektor mentah $\mathbf{f}$ diubah menjadi

$$
\hat{\mathbf{f}} = \frac{\mathbf{f}}{\lVert \mathbf{f} \rVert_2},
\qquad
\lVert \mathbf{f} \rVert_2 = \sqrt{\sum_{i=1}^{128} f_i^2}
$$

sehingga $\lVert \hat{\mathbf{f}} \rVert_2 = 1$. Normalisasi inilah yang memungkinkan cosine similarity dihitung sebagai perkalian titik biasa pada Bab 4.

**Contoh nilai nyata dari satu frame pengujian:**

| Besaran | Nilai |
|---|---|
| Norma vektor mentah $\lVert \mathbf{f} \rVert_2$ sebelum normalisasi | 8,959312 |
| 10 nilai pertama vektor mentah | −0,721465; 0,778258; 1,476333; 0,298454; 1,147470; −0,918555; 0,553795; 0,866673; 0,030092; 1,188837 |
| Norma setelah normalisasi | 1,000000 |
| 12 nilai pertama **embedding ternormalisasi** yang disimpan | −0,080527; 0,086866; 0,164782; 0,033312; 0,128076; −0,102525; 0,061812; 0,096734; 0,003359; 0,132693; 0,074008; 0,047280 |

### 3.5 Proses Pengolahan Sampel Foto Setiap Mahasiswa

Antarmuka enrollment menyediakan **10 field sampel secara bawaan** (*Sampel Foto 1–10*) yang jumlahnya dapat ditambah atau dikurangi pengguna. Di sisi backend, endpoint batch `POST /api/students/{id}/photos/batch` (`backend/app.py:770-787`) menerima jumlah dinamis **1 sampai 25 foto** per proses — tidak wajib tepat 10. Untuk setiap berkas, pipeline yang sama dijalankan secara individual dan berurutan:

1. `analyze_photo(raw)` memvalidasi berkas dan mengekstrak **satu embedding per foto** (`backend/app.py:533-598, 801-802`).
2. Duplikat diperiksa dua lapis: hash SHA-256 yang sama di dalam satu batch (`seen_digests`, `backend/app.py:791, 816-821`) dan hash yang sudah ada di database untuk mahasiswa tersebut (`database.photo_exists`, `backend/app.py:822-827`).
3. Validasi seluruh berkas diselesaikan **sebelum** penyimpanan apa pun. Bila ada satu berkas gagal, seluruh batch ditolak (400) dan tidak ada foto yang tersimpan (`backend/app.py:832-842`).
4. Bila semua lolos, setiap foto dipersistensikan satu per satu; kegagalan pada tahap penyimpanan memicu rollback foto-foto yang sudah tersimpan dalam batch yang sama (`backend/app.py:844-857`).

Endpoint tunggal lama (`POST /api/students/{id}/photo`, `.../enroll`, dan `PUT .../photo`) tetap tersedia dan memakai fungsi yang sama.

### 3.6 Penyimpanan Individual, Bukan Penggabungan

**Embedding disimpan secara individual per foto; tidak digabung, tidak dirata-rata, dan tidak dibentuk prototipe/template tunggal.**

Buktinya adalah relasi basis datanya: satu baris `photos` untuk setiap foto dan satu baris `embeddings` untuk setiap foto (`backend/db_mysql.py:325-339`), serta cara galeri dimuat kembali sebagai matriks berisi satu baris per foto yang berlabel `student_id` (`backend/db_mysql.py:341-352`; `backend/matcher.py:20-37`). Pada pengenalan, skor seorang mahasiswa adalah **skor maksimum** di antara embedding-embedding fotonya (Bab 4.3), bukan skor terhadap embedding rata-rata. Konsekuensinya, menambah sampel memperkaya galeri dengan templat tambahan, dan kualitas pencocokan ditentukan oleh templat yang paling mirip dengan wajah kamera.

Gambar 3.1 (alur simpan) diringkas sebagai berikut: foto → `persist_photo()` menulis JPEG sanitasi ke `data/enrollments/<id>/<uuid>.jpg` (`backend/app.py:631-644`) → `add_enrollment()` menyisipkan baris `photos` lalu baris `embeddings` dengan vektor `vector.tobytes()` (`backend/db_mysql.py:329-338`).

---

## 4. Proses Pengenalan Wajah

### 4.1 Pengambilan Citra Melalui Kamera

Kamera dijalankan oleh thread `CameraWorker` (`backend/camera.py:83-272`):

- Pembukaan kamera di Windows memakai DirectShow: `cv2.VideoCapture(index, cv2.CAP_DSHOW)`, dengan fallback ke backend default OpenCV bila gagal (`backend/camera.py:257-268`).
- Resolusi dan laju yang diminta diatur lewat `CAP_PROP_FRAME_WIDTH/HEIGHT/FPS`; bawaan program adalah 1280×720 dan 15 FPS (`backend/config.py:43-45`, dipakai pada `backend/camera.py:269-271`).
- Thread membaca frame dalam loop; hanya frame JPEG terbaru yang disimpan untuk stream (`backend/camera.py:226-245, 334-339`). Kegagalan baca memicu reconnect otomatis.
- Kamera hanya aktif bila sesi perkuliahan sedang terbuka; membuka sesi menyalakan kamera dan menutup sesi mematikannya (`backend/app.py:382-383` beserta handler sesi).

### 4.2 Preprocessing dan Ekstraksi Fitur Secara Real-Time

`CameraWorker._recognize(frame)` (`backend/camera.py:274-304`) menjalankan pipeline yang sama dengan enrollment, dengan perbedaan penting: **tidak ada syarat tepat satu wajah** — semua wajah pada frame diproses satu per satu (`pipeline.analyze()` pada `backend/face_pipeline.py:104-119`).

- Pengenalan hanya dilakukan tiap `RECOGNITION_INTERVAL` (bawaan 0,4 detik, `backend/config.py:46`) agar stream tetap ringan; di antara interval tersebut hasil terakhir dipakai kembali untuk anotasi (`backend/camera.py:233-245`).
- Untuk setiap wajah: validasi kualitas dijalankan; embedding diekstrak **hanya bila kualitas lolos** (`backend/face_pipeline.py:116-117`). Wajah berkualitas rendah diberi label *“Kualitas rendah”* dan tidak dibandingkan.

### 4.3 Perbandingan Embedding dengan Data Enrollment (Pencocokan 1:N)

Galeri dimuat dari database sebagai matriks $M$ berisi satu baris per foto enrollment. Setiap baris dinormalisasi ulang (L2) saat pemuatan dan baris yang tidak berdimensi 128 atau bernorma nol dilewati (`backend/matcher.py:20-37`):

```python
scores = self._matrix @ embedding
```

(`backend/matcher.py:47`)

Secara matematis, untuk embedding kamera $\mathbf{x}$ (sudah ternormalisasi) dan galeri $G = \{\mathbf{g}_1, \dots, \mathbf{g}_N\}$:

$$
s_j = \mathbf{g}_j^{\top} \mathbf{x} = \sum_{i=1}^{128} g_{ji}\, x_i,
\qquad j = 1, \dots, N
$$

Kemudian diambil skor terbaik **per mahasiswa** (karena satu mahasiswa memiliki banyak templat foto):

$$
S(m) = \max\{\, s_j : \text{foto-}j \text{ milik mahasiswa } m \,\}
$$

dan mahasiswa terbaik adalah $\arg\max_m S(m)$ (`backend/matcher.py:49-62`). Program juga menghitung *margin* (selisih skor terbaik dengan terbaik kedua) untuk informasi, tetapi **keputusan identitas hanya berdasarkan ambang skor** pada Bab 4.5.

### 4.4 Metode dan Rumus Kemiripan (Cosine Similarity)

Metode yang digunakan adalah **cosine similarity** antar-vektor embedding ternormalisasi. Rumus umumnya:

$$
\cos(\mathbf{u}, \mathbf{v}) =
\frac{\mathbf{u} \cdot \mathbf{v}}{\lVert \mathbf{u} \rVert_2 \,\lVert \mathbf{v} \rVert_2}
=
\frac{\sum_{i=1}^{128} u_i v_i}
{\sqrt{\sum_{i=1}^{128} u_i^2}\;\sqrt{\sum_{i=1}^{128} v_i^2}}
$$

| Variabel | Makna |
|---|---|
| $\mathbf{u}$ | Embedding wajah dari kamera (128-D, telah dinormalisasi program sehingga $\lVert\mathbf{u}\rVert_2 = 1$) |
| $\mathbf{v}$ | Satu embedding galeri dari database (128-D, ternormalisasi saat enrollment dan saat dimuat) |
| $u_i, v_i$ | Komponen ke-$i$ dari kedua vektor, $i = 1, \dots, 128$ |
| $\mathbf{u}\cdot\mathbf{v}$ | Perkalian titik (dot product); karena kedua vektor ber-norma 1, nilai inilah yang sebenarnya dihitung program sebagai `matrix @ embedding` |
| $\cos(\mathbf{u},\mathbf{v})$ | Kemiripan sudut: mendekati 1 berarti arah vektor hampir sama (wajah sangat mirip), mendekati 0 berarti tidak berhubungan, negatif berarti berlawanan arah |

Karena kedua vektor ternormalisasi, penyebut bernilai 1 dan cosine similarity sama dengan perkalian titik. Inilah sebabnya normalisasi L2 pada Bab 3.4 merupakan bagian esensial dari pengukuran ini.

**Contoh perhitungan nyata.** Dua frame orang yang sama pada pengujian menghasilkan embedding dengan cosine similarity **0,5533**. Sebagai pemeriksaan kewarasan, cosine sebuah embedding terhadap dirinya sendiri adalah tepat **1,0**. Perlu dicatat bahwa nilai 0,5533 berasal dari frame uji yang telah dipertajam secara artifisial; nilai ini di bawah threshold bawaan 0,62, sehingga pada konfigurasi bawaan pasangan frame uji tersebut akan berlabel *UNKNOWN* — ilustrasi langsung bahwa keputusan sistem sepenuhnya ditentukan oleh perbandingan skor terhadap threshold.

### 4.5 Nilai Threshold dan Penentuan Identitas

Threshold yang dipakai adalah **threshold sesi perkuliahan** yang tersimpan di tabel `sessions.threshold`. Jika tidak ada sesi terbuka, dipakai `FACE_THRESHOLD` bawaan **0,62** (`backend/app.py:345-347`; `backend/config.py:48`). Nilai threshold dapat diubah dosen melalui API/UI dalam rentang yang divalidasi program, yaitu 0,40–0,85 (`parse_threshold()`, `backend/app.py:133-138`).

Keputusan dilakukan pada `backend/camera.py:285-296`:

```python
match = self.gallery.match(item["embedding"]) if self.gallery else None
if match and match["score"] >= threshold:
    name = self.on_recognized(match["student_id"], match["score"])
    ...
else:
    item["label"] = "UNKNOWN"
```

Aturannya bersifat **open-set 1:N**: embedding kamera dibandingkan dengan *seluruh* galeri; mahasiswa dengan skor per-templat maksimum tertinggi ditetapkan sebagai kandidat; kandidat hanya diterima bila skornya $\geq$ threshold. Bila tidak ada kandidat yang mencapai threshold — termasuk wajah orang yang belum terdaftar — wajah dilabeli **UNKNOWN** dan tidak dipaksa menjadi mahasiswa mana pun.

### 4.6 Pencatatan Presensi

Bila kandidat diterima, fungsi `on_recognized(student_id, score)` (`backend/app.py:335-343`) memastikan sesi sedang terbuka dan mahasiswa ada, lalu mencatat kehadiran:

```python
database.record_attendance(
    session["id"], student_id, round(float(score), 4), "Otomatis"
)
```

Penyimpanan memakai `INSERT IGNORE` terhadap kunci unik `(session_id, student_id)` (`backend/db_mysql.py:356-374`), sehingga wajah yang sama yang dikenali berulang kali dalam satu sesi hanya menghasilkan **satu baris presensi** — baris berikutnya diabaikan tanpa galat, dan nama mahasiswa tetap dikembalikan untuk label kotak anotasi. Metode pencatatan dibedakan menjadi `Otomatis` (dari pengenalan wajah, dengan skor cosine tersimpan) dan `Koreksi` (koreksi manual dosen).

---

## 5. Diagram Alur Sistem

### 5.1 Alur Preprocessing Citra

```mermaid
flowchart TD
    A[Dokumen Masuk / Frame Kamera] --> B{Validasi enrollment?}
    B --> C[Ukuran berkas dan magic byte JPEG]
    C --> D{Ukuran ≤ 5 MB dan JPEG valid?}
    D -- Tidak --> X1[Tolak: invalid_file / too_large]
    D -- Ya --> E[Sama: imdecode IMREAD_COLOR]
    E --> F{Resolusi ≥ 640×480?}
    F -- Tidak --> X2[Tolak: too_small]
    F -- Ya --> G[YuNet detect: bounding box, 5 landmark, skor]
    G --> H{Wajah terdeteksi?}
    H -- 0 --> X3[Tolak: no_face]
    H -- Lebih dari 1 --> X4[Tolak enrollment: multiple_faces]
    H -- Tepat 1 / per wajah --> I[quality_check: crop grayscale]
    I --> J{Ukuran wajah ≥ 64 px?}
    J -- Tidak --> X5[Gagal kualitas: wajah_terlalu_kecil]
    J -- Ya --> K{Varians Laplacian ≥ 35 dan kecerahan 45–220?}
    K -- Tidak --> X6[Gagal kualitas: buram / gelap / terang]
    K -- Ya --> L[SFace alignCrop internal OpenCV]
    L --> M[SFace feature 128-D]
    M --> N[Normalisasi L2 oleh program]
    N --> O[Hasil: embedding siap simpan / bandingkan]
```

### 5.2 Alur Enrollment Sampel Foto Mahasiswa

```mermaid
flowchart TD
    A[Pengguna memilih sampel di UI, bawaan 10 field] --> B[Frontend: cek tipe JPEG, ukuran, dimensi, hash duplikat]
    B --> C[POST /photos/validate per foto, status YuNet di UI]
    C --> D{Pengguna menekan Simpan dan Proses Enrollment}
    D --> E[POST /photos/batch: 1–25 berkas]
    E --> F[Backend analyze_photo tiap berkas]
    F --> G{Ada yang gagal atau duplikat hash?}
    G -- Ya, dalam batch --> H[400: tidak ada foto disimpan, hasil per berkas]
    G -- Ya, terhadap database --> H
    G -- Tidak --> I[persist_photo: tulis JPEG sanitasi ke data/enrollments]
    I --> J[add_enrollment: insert photos]
    J --> K[add_enrollment: insert embeddings BLOB 512 byte]
    K --> L{Semua berhasil?}
    L -- Tidak --> M[Rollback batch: hapus baris dan berkas yang terlanjur tersimpan]
    L -- Ya --> N[gallery.invalidate: galeri dimuat ulang saat pencocokan berikutnya]
    N --> O[201: student, daftar photos, saved, results]
```

### 5.3 Alur Ekstraksi Fitur

```mermaid
flowchart TD
    A[Citra dan satu baris wajah YuNet 15 nilai] --> B[alignCrop oleh FaceRecognizerSF internal]
    B --> C[Wajah sejajar 112x112x3 uint8 hasil pengukuran OpenCV 4.12]
    C --> D[feature oleh FaceRecognizerSF internal]
    D --> E[Vektor mentah 128-D float32]
    E --> F{Norma vektor = 0?}
    F -- Ya --> G[Tolak: embedding gagal]
    F -- Tidak --> H[Program: feature dibagi norma L2]
    H --> I[Embedding ternormalisasi, norma = 1]
    I --> J{Kontek pemanggilan}
    J --> K[Enrollment: tobytes disimpan ke embeddings]
    J --> L[Kamera: dibandingkan ke galeri]
```

### 5.4 Alur Pengenalan Wajah Real-Time

```mermaid
flowchart TD
    A[Sesi dibuka] --> B[CameraWorker start thread kamera]
    B --> C[VideoCapture DirectShow dan atur 1280x720 15 FPS]
    C --> D[Baca frame terbaru]
    D --> E{Interval pengenalan 0,4 detik tercapai?}
    E -- Tidak --> I[Anotasi memakai hasil terakhir dan stream JPEG]
    E -- Ya --> F[Pipeline analyze per wajah]
    F --> G{Kualitas wajah lolos?}
    G -- Tidak --> H[Label Kualitas rendah]
    G -- Ya --> J[Embedding kamera 128-D ternormalisasi]
    J --> K[Gallery match: cosine ke semua templat]
    K --> L[Skor maksimum per mahasiswa]
    L --> M{Skor terbaik ≥ threshold sesi, bawaan 0,62?}
    M -- Tidak --> N[Label UNKNOWN]
    M -- Ya --> O[on_recognized: catat presensi Otomatis]
    O --> P{Baris presensi baru?}
    P -- Ya --> Q[INSERT attendance dengan skor cosine 4 desimal]
    P -- Duplikat sesi --> R[INSERT IGNORE: tidak ada baris ganda]
    Q --> S[Label nama mahasiswa pada kotak wajah]
    R --> S
    I --> D
    H --> I
    N --> I
    S --> I
```

---

## 6. Tabel Tahapan Pengolahan Citra

| No | Tahapan | Metode atau Algoritma | Fungsi Program | Input | Output | Tujuan |
|---|---|---|---|---|---|---|
| 1 | Pembacaan berkas foto | Dekode JPEG | `cv2.imdecode(..., IMREAD_COLOR)` di `analyze_photo()` (`app.py:554`) | `bytes` berkas JPEG | Larik BGR `uint8` | Mengubah berkas menjadi citra yang dapat diolah |
| 2 | Pembacaan frame kamera | Akuisisi DirectShow | `VideoCapture.read()` di `CameraWorker._run()` (`camera.py:227`) | Perangkat kamera | Frame BGR terbaru | Menyediakan citra real-time |
| 3 | Validasi ukuran berkas | Perbandingan panjang byte | `analyze_photo()` (`app.py:543-548`) | `len(raw)` | Lolos / `too_large` | Membatasi beban dan mencegah berkas berlebih |
| 4 | Validasi format JPEG | Pemeriksaan magic byte `FF D8 FF` | `analyze_photo()` (`app.py:549-552`) | 3 byte pertama | Lolos / `invalid_file` | Menjamin berkas benar-benar JPEG |
| 5 | Validasi resolusi | Perbandingan dimensi | `analyze_photo()` (`app.py:559-564`) | Lebar dan tinggi citra | Lolos / `too_small` | Menjamin informasi wajah memadai |
| 6 | Deteksi wajah | CNN YuNet (pretrained, internal OpenCV) | `FacePipeline.detect()` (`face_pipeline.py:65-71`) | Frame BGR | Larik $N\times15$ | Menemukan wajah, bounding box, landmark, skor |
| 7 | Penentuan bounding box | Pemotongan koordinat + clipping | `quality_check()` dan `analyze()` (`face_pipeline.py:74-81,108`) | Kolom 0–3 baris wajah | $(x,y,w,h)$ dan crop | Menentukan wilayah wajah |
| 8 | Deteksi landmark | 5 titik oleh YuNet (internal) | Diteruskan utuh ke `alignCrop()` (`face_pipeline.py:97`) | Baris wajah YuNet | 5 pasang koordinat | Jangkar penyelarasan wajah |
| 9 | Konversi grayscale kualitas | `COLOR_BGR2GRAY` | `quality_check()` (`face_pipeline.py:85`) | Crop bounding box BGR | Matriks grayscale | Mengukur blur dan kecerahan |
| 10 | Validasi kualitas wajah | Ukuran wajah, varians Laplacian, rerata kecerahan | `quality_check()` (`face_pipeline.py:73-94`) | Crop grayscale | Lolos / alasan gagal | Menolak wajah tidak layak ekstraksi |
| 11 | Face alignment | Transformasi geometri internal OpenCV | `recognizer.alignCrop()` (`face_pipeline.py:97`) | Frame + baris wajah | Wajah sejajar 112×112 (terukur) | Menyamakan pose/skala wajah |
| 12 | Ekstraksi fitur | CNN SFace (pretrained, internal OpenCV) | `recognizer.feature()` (`face_pipeline.py:98`) | Wajah sejajar | Vektor mentah 128-D | Mengubah wajah menjadi representasi numerik |
| 13 | Normalisasi embedding | Pembagian norma L2 (L2 normalization) | `FacePipeline.embedding()` (`face_pipeline.py:99-102`) | Vektor mentah 128-D | Vektor ternormalisasi, norm = 1 | Menjadikan cosine = perkalian titik |
| 14 | Penyimpanan enrollment | Tulis JPEG sanitasi + `INSERT` BLOB | `persist_photo()` (`app.py:631-644`), `add_enrollment()` (`db_mysql.py:325-339`) | Foto + embedding | Baris `photos` dan `embeddings` | Membangun galeri biometrik |
| 15 | Pencocokan 1:N | Cosine similarity + maksimum per mahasiswa | `Gallery.match()` (`matcher.py:39-62`) | Embedding kamera + galeri | Kandidat, skor, margin | Menentukan identitas terbaik |
| 16 | Keputusan threshold | Perbandingan skor ≥ threshold sesi (bawaan 0,62) | `_recognize()` (`camera.py:285-296`) | Skor kandidat | Diterima / `UNKNOWN` | Penerimaan open-set |
| 17 | Pencatatan presensi | `INSERT IGNORE` kunci unik sesi+mahasiswa | `record_attendance()` (`db_mysql.py:356-374`) | Sesi, mahasiswa, skor | Satu baris `attendance` per sesi | Mencatat kehadiran `Otomatis` tanpa duplikat |

Tahapan yang **tidak digunakan** program secara eksplisit: resize citra oleh program, konversi BGR→RGB, normalisasi piksel (mean/std), equalisasi histogram, dan perataan/penajaman citra. Tahapan-tahapan tersebut tidak boleh diklaim sebagai preprocessing BioPresensi.

---

## 7. Struktur Penyimpanan Database

Database yang dipakai adalah MySQL/MariaDB `biopresensi` dengan skema pada `backend/migrations/001_init.sql` (beserta migrasi pelebaran ID subjek `002_student_id_len.sql`, yang dicatat pada tabel `schema_migrations`). Konfigurasi koneksinya dibaca dari `.env` melalui `Config` (`backend/config.py:31-36`): engine `mysql`, host `127.0.0.1`, port `3306`, database `biopresensi`, pengguna `root`.

### 7.1 Tabel dan Isi Data

| Tabel | Kolom penting | Isi |
|---|---|---|
| `students` | `id` VARCHAR(16) PK (`S01`, `ID-59`, dst.), `name`, `nim` UNIQUE, `program`, `note`, `created_at` | Identitas mahasiswa |
| `photos` | `id` INT PK auto-increment, `student_id` FK, `filename` VARCHAR(255), `sha256` CHAR(64), `created_at`; unik pada `(student_id, sha256)` | Satu baris per foto enrollment; `filename` adalah path relatif `<student_id>/<uuid>.jpg` di bawah `data/enrollments/` |
| `embeddings` | `id` INT PK, `photo_id` FK, `model` VARCHAR(64), `dim` SMALLINT, `vector` BLOB | Satu vektor SFace per foto: `dim = 128`, `vector` = 512 byte float32 ternormalisasi (`vector.tobytes()`, `db_mysql.py:337`) |
| `sessions` | `id` VARCHAR(16) PK (`SESI-01`, dst.), `label`, `title`, `room`, `mode`, `class_name`, `time_window`, `threshold` DOUBLE, `engine`, `start_at`, `end_at` | Sesi perkuliahan; `end_at IS NULL` berarti sesi berjalan; `threshold` adalah ambang pengenalan sesi |
| `attendance` | `id` INT PK, `session_id` FK, `student_id` FK, `recorded_at`, `score` DOUBLE NULL, `method` ENUM(`Otomatis`, `Koreksi`); unik pada `(session_id, student_id)` | Hasil presensi; `score` adalah cosine similarity untuk metode `Otomatis` dan NULL untuk `Koreksi` manual |

### 7.2 Hubungan Antar-Tabel

```mermaid
erDiagram
    students ||--o{ photos : "memiliki"
    photos ||--o{ embeddings : "memiliki per foto"
    sessions ||--o{ attendance : "memiliki kehadiran"
    students ||--o{ attendance : "hadir pada sesi"
    students {
        varchar id PK
        varchar name
        varchar nim UK
    }
    photos {
        int id PK
        varchar student_id FK
        varchar filename
        char sha256
    }
    embeddings {
        int id PK
        int photo_id FK
        varchar model
        smallint dim
        blob vector
    }
    sessions {
        varchar id PK
        double threshold
        datetime end_at
    }
    attendance {
        int id PK
        varchar session_id FK
        varchar student_id FK
        double score
        enum method
    }
```

Seluruh relasi adalah FK InnoDB dengan `ON DELETE CASCADE ON UPDATE CASCADE` (`001_init.sql:26-28, 40-42, 73-78`). Konsekuensinya:

- Menghapus mahasiswa menghapus foto, embedding, dan presensinya secara berjenjang.
- Mengubah ID mahasiswa (misalnya dari `S01` menjadi `ID-59` melalui endpoint edit) ikut memindahkan baris `photos` dan `attendance` karena cascade pembaruan.
- Menghapus satu baris `photos` (misalnya saat rollback batch) menghapus embedding-nya.
- Kunci unik `(session_id, student_id)` pada `attendance` adalah mekanisme pencegahan presensi ganda pada tataran basis data, yang dimanfaatkan `INSERT IGNORE` saat pencatatan otomatis.

### 7.3 Pembagian Penyimpanan: Berkas Foto vs Basis Data

Foto mahasiswa **tidak** disimpan sebagai BLOB di database. Isi foto disimpan sebagai berkas JPEG hasil encoding ulang (kualitas 92, tanpa EXIF) pada `backend/data/enrollments/<student_id>/<uuid>.jpg` (`app.py:636-644`), dan database hanya menyimpan **metadata** (`filename` relatif dan `sha256` untuk anti-duplikat) pada `photos` serta **vektor embedding** pada `embeddings`. Pemisahan ini berarti galeri pengenalan (`gallery_rows()`) dapat dimuat hanya dari database tanpa membaca berkas foto.

---

## 8. Kesimpulan

### 8.1 Perbedaan Preprocessing, Deteksi, Ekstraksi Fitur, Enrollment, dan Pengenalan

| Istilah | Definisi dalam konteks BioPresensi | Dilakukan oleh |
|---|---|---|
| **Preprocessing** | Validasi berkas/resolusi, dekode citra, clipping bounding box untuk crop kualitas, dan konversi grayscale sebatas analisis kualitas. Tidak ada resize, konversi RGB, atau normalisasi piksel oleh program. | Program (`analyze_photo`, `quality_check`) |
| **Deteksi wajah** | Menemukan wajah beserta bounding box, 5 landmark, dan skor deteksi di dalam citra/frame. | YuNet (internal OpenCV) |
| **Ekstraksi fitur** | alignment internal lalu pemetaan wajah sejajar menjadi vektor 128-D, kemudian normalisasi L2 oleh program. | SFace (internal) + program (normalisasi) |
| **Enrollment** | Proses offline membangun galeri: validasi tiap sampel, ekstraksi embedding, penyimpanan foto sanitasi dan BLOB per foto secara individual, terikat pada mahasiswa. | Program (backend) |
| **Pengenalan wajah** | Proses online 1:N: embedding kamera dibandingkan ke seluruh galeri dengan cosine similarity, diambil maksimum per mahasiswa, dan diterima bila ≥ threshold sesi; jika diterima dicatat sebagai presensi `Otomatis`, jika tidak dilabeli `UNKNOWN`. | Program (`matcher`, `camera`) di atas embedding SFace |

Dengan kata lain, preprocessing menjamin *citra layak olah*, deteksi menjamin *wajah ditemukan beserta geometrinya*, ekstraksi fitur menjamin *wajah menjadi vektor yang dapat dibandingkan*, enrollment menjamin *vektor tersebut tersimpan sebagai galeri per mahasiswa*, dan pengenalan menjamin *keputusan identitas dibuat hanya bila skor terbaik melampaui threshold*.

### 8.2 Pelatihan Ulang Model

**Sistem tidak melakukan pelatihan ulang (retraining), fine-tuning, maupun update bobot model apa pun.** Kedua model adalah ONNX pretrained yang dimuat apa adanya (`FaceDetectorYN.create`, `FaceRecognizerSF.create`), diverifikasi checksum-nya, dan dipakai hanya untuk inferensi. “Enrollment” pada BioPresensi bukanlah pelatihan: tidak ada optimasi loss, backpropagation, atau perubahan parameter jaringan — yang dilakukan hanyalah ekstraksi embedding dari foto-foto mahasiswa dan penyimpanannya sebagai templat galeri. Skrip `evaluate.py` pun hanya *mengevaluasi* (menghitung Rank-1/FAR/FRR/EER dengan threshold cosine yang dapat diatur), bukan melatih model.

### 8.3 Penutup

Kekuatan pendekatan ini adalah kesederhanaan dan kecepatan: model kecil yang sudah terlatih, satu vektor 512 byte per foto, perbandingan berupa perkalian matriks, dan keputusan open-set berbasis satu threshold sesi. Konsekuensinya, kualitas sistem sangat bergantung pada mutu sampel enrollment dan kondisi kamera, karena tidak ada satu pun tahap adaptasi model di dalam sistem.

---

## Referensi

1. OpenCV. *DNN-based Face Detection and Recognition* (tutorial: `FaceDetectorYN`, `FaceRecognizerSF`, `alignCrop`, `feature`, format keluaran 15 kolom, dan contoh cosine similarity). https://docs.opencv.org/4.x/d0/dd4/tutorial_dnn_face.html
2. OpenCV. Dokumentasi kelas `cv::FaceDetectorYN` dan `cv::FaceRecognizerSF` (API `create`, `detect`, `setInputSize`, `alignCrop`, `feature`, `match`). https://docs.opencv.org/4.x/df/d20/classcv_1_1FaceDetectorYN.html dan https://docs.opencv.org/4.x/da/d09/classcv_1_1FaceRecognizerSF.html
3. Wu, W., Peng, H., & Yu, S. (2023). *YuNet: A Tiny Millisecond-level Face Detector*. Machine Intelligence Research, 20(5), 656–665. https://doi.org/10.1007/s11633-023-1423-y
4. Zhong, Y., Deng, W., Hu, J., Zhao, D., Li, X., & Wen, D. (2021). *SFace: Sigmoid-Constrained Hypersphere Loss for Robust Face Recognition*. IEEE Transactions on Image Processing, 30, 2587–2598. https://doi.org/10.1109/TIP.2020.3048632 (arXiv:2205.12010)
5. OpenCV Zoo. Model `face_detection_yunet` dan `face_recognition_sface` (berkas ONNX, performa WIDER Face/LFW, dan cara pengunduhan). https://github.com/opencv/opencv_zoo/tree/main/models/face_detection_yunet dan https://github.com/opencv/opencv_zoo/tree/main/models/face_recognition_sface
6. Source code proyek BioPresensi: `backend/face_pipeline.py`, `backend/app.py`, `backend/camera.py`, `backend/matcher.py`, `backend/config.py`, `backend/db_mysql.py`, `backend/migrations/001_init.sql`, `backend/models/README.md`.
