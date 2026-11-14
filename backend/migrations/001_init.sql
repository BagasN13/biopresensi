-- BioPresensi — schema awal MySQL/MariaDB (XAMPP).
-- Dijalankan di database `biopresensi` (lihat backend/migrate.py).
-- Semua tabel InnoDB + utf8mb4 agar nama (mis. "Sya'idah") aman.

CREATE TABLE IF NOT EXISTS students (
    id          VARCHAR(16)  NOT NULL,
    name        VARCHAR(120) NOT NULL,
    nim         VARCHAR(20)  NOT NULL,
    program     VARCHAR(80)  NOT NULL,
    note        VARCHAR(100) NULL,
    created_at  DATETIME     NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_students_nim (nim)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Satu baris per foto enrollment yang diunggah.
CREATE TABLE IF NOT EXISTS photos (
    id          INT UNSIGNED NOT NULL AUTO_INCREMENT,
    student_id  VARCHAR(16)  NOT NULL,
    filename    VARCHAR(255) NOT NULL,
    sha256      CHAR(64)     NOT NULL,
    created_at  DATETIME     NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_photos_student_sha256 (student_id, sha256),
    KEY idx_photos_student (student_id),
    CONSTRAINT fk_photos_student
        FOREIGN KEY (student_id) REFERENCES students (id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Embedding SFace 128-D per foto, disimpan sebagai BLOB float32 (512 byte).
CREATE TABLE IF NOT EXISTS embeddings (
    id        INT UNSIGNED     NOT NULL AUTO_INCREMENT,
    photo_id  INT UNSIGNED     NOT NULL,
    model     VARCHAR(64)      NOT NULL,
    dim       SMALLINT UNSIGNED NOT NULL,
    vector    BLOB             NOT NULL,
    PRIMARY KEY (id),
    KEY idx_embeddings_photo (photo_id),
    CONSTRAINT fk_embeddings_photo
        FOREIGN KEY (photo_id) REFERENCES photos (id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Sesi kuliah. `end_at IS NULL` berarti sesi sedang berjalan.
CREATE TABLE IF NOT EXISTS sessions (
    id           VARCHAR(16)  NOT NULL,
    label        VARCHAR(60)  NOT NULL,
    title        VARCHAR(160) NOT NULL,
    room         VARCHAR(60)  NOT NULL,
    mode         VARCHAR(80)  NOT NULL,
    class_name   VARCHAR(80)  NOT NULL,
    time_window  VARCHAR(80)  NOT NULL,
    threshold    DOUBLE       NOT NULL,
    engine       VARCHAR(100) NOT NULL,
    start_at     DATETIME     NOT NULL,
    end_at       DATETIME     NULL,
    PRIMARY KEY (id),
    KEY idx_sessions_start (start_at, id)
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;

-- Kehadiran unik per sesi + mahasiswa.
CREATE TABLE IF NOT EXISTS attendance (
    id           INT UNSIGNED NOT NULL AUTO_INCREMENT,
    session_id   VARCHAR(16)  NOT NULL,
    student_id   VARCHAR(16)  NOT NULL,
    recorded_at  DATETIME     NOT NULL,
    score        DOUBLE       NULL,
    method       ENUM('Otomatis', 'Koreksi') NOT NULL,
    PRIMARY KEY (id),
    UNIQUE KEY uq_attendance_session_student (session_id, student_id),
    KEY idx_attendance_session (session_id),
    CONSTRAINT fk_attendance_session
        FOREIGN KEY (session_id) REFERENCES sessions (id)
        ON DELETE CASCADE ON UPDATE CASCADE,
    CONSTRAINT fk_attendance_student
        FOREIGN KEY (student_id) REFERENCES students (id)
        ON DELETE CASCADE ON UPDATE CASCADE
) ENGINE=InnoDB DEFAULT CHARSET=utf8mb4 COLLATE=utf8mb4_general_ci;
