import re
import sqlite3
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

SEED_STUDENTS = [
    ("S01", "Bagasnanta Purnomo", "2108101001", "Teknik Informatika", None),
    ("S02", "Chandra Dvaipayana", "2108101002", "Teknik Informatika", None),
    ("S03", "Kurniatus Sya'idah", "2108101003", "Teknik Informatika", "Hijab"),
    ("S04", "M. Abdan Nugroho", "2108101004", "Teknik Informatika", None),
    ("S05", "M. Farhan Fikrillah", "2108101005", "Teknik Informatika", None),
    ("S06", "Moh. Indra Ramadhani", "2108101006", "Teknik Informatika", None),
    ("S07", "M. Bustami", "2108101007", "Teknik Informatika", None),
    ("S08", "Teuku M. Fariz S.M", "2108101008", "Teknik Informatika", "Kacamata"),
    ("S09", "Sendy Ahmad", "2108101009", "Teknik Informatika", None),
    ("S10", "Tio Andika", "2108101010", "Teknik Informatika", None),
]

SCHEMA = """
CREATE TABLE IF NOT EXISTS students (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    nim TEXT NOT NULL UNIQUE,
    program TEXT NOT NULL,
    note TEXT,
    created_at TEXT NOT NULL
);

CREATE TABLE IF NOT EXISTS photos (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    filename TEXT NOT NULL,
    sha256 TEXT NOT NULL,
    created_at TEXT NOT NULL,
    UNIQUE(student_id, sha256)
);

CREATE TABLE IF NOT EXISTS embeddings (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    photo_id INTEGER NOT NULL REFERENCES photos(id) ON DELETE CASCADE,
    model TEXT NOT NULL,
    dim INTEGER NOT NULL,
    vector BLOB NOT NULL
);

CREATE TABLE IF NOT EXISTS sessions (
    id TEXT PRIMARY KEY,
    label TEXT NOT NULL,
    title TEXT NOT NULL,
    room TEXT NOT NULL,
    mode TEXT NOT NULL,
    class_name TEXT NOT NULL,
    time_window TEXT NOT NULL,
    threshold REAL NOT NULL,
    engine TEXT NOT NULL,
    start_at TEXT NOT NULL,
    end_at TEXT
);

CREATE TABLE IF NOT EXISTS attendance (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    session_id TEXT NOT NULL REFERENCES sessions(id) ON DELETE CASCADE,
    student_id TEXT NOT NULL REFERENCES students(id) ON DELETE CASCADE,
    recorded_at TEXT NOT NULL,
    score REAL,
    method TEXT NOT NULL CHECK (method IN ('Otomatis', 'Koreksi')),
    UNIQUE (session_id, student_id)
);

CREATE INDEX IF NOT EXISTS idx_attendance_session ON attendance(session_id);
CREATE INDEX IF NOT EXISTS idx_photos_student ON photos(student_id);
CREATE INDEX IF NOT EXISTS idx_embeddings_photo ON embeddings(photo_id);
"""


def now_local():
    return datetime.now().astimezone()


def iso(moment):
    return moment.isoformat(timespec="seconds")


def initials(name):
    parts = [part for part in name.split() if part]
    return "".join(part[0].upper() for part in parts[:2])


def student_sort_key(student_id):
    """Urutan alami: ``ID-2`` sebelum ``ID-10`` dan ``S9`` sebelum ``S10``."""
    match = re.fullmatch(r"([A-Za-z]+)-?(\d+)", student_id or "")
    if match:
        return (match.group(1).upper(), int(match.group(2)))
    return ((student_id or "").upper(), 0)


class Database:
    def __init__(self, path):
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.initialize()

    @contextmanager
    def connect(self):
        connection = sqlite3.connect(self.path, timeout=10)
        connection.row_factory = sqlite3.Row
        connection.execute("PRAGMA foreign_keys = ON")
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    def initialize(self):
        with self.connect() as connection:
            connection.execute("PRAGMA journal_mode = WAL")
            connection.executescript(SCHEMA)
            count = connection.execute("SELECT COUNT(*) AS total FROM students").fetchone()
            if count["total"] == 0:
                created_at = iso(now_local())
                connection.executemany(
                    "INSERT INTO students (id, name, nim, program, note, created_at) "
                    "VALUES (?, ?, ?, ?, ?, ?)",
                    [(*student, created_at) for student in SEED_STUDENTS],
                )

    # Students ---------------------------------------------------------

    def list_students(self):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT s.id, s.name, s.nim, s.program, s.note, "
                "COUNT(p.id) AS photos "
                "FROM students s LEFT JOIN photos p ON p.student_id = s.id "
                "GROUP BY s.id ORDER BY s.id"
            ).fetchall()
        return sorted((dict(row) for row in rows), key=lambda row: student_sort_key(row["id"]))

    def get_student(self, student_id):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT s.id, s.name, s.nim, s.program, s.note, "
                "COUNT(p.id) AS photos "
                "FROM students s LEFT JOIN photos p ON p.student_id = s.id "
                "WHERE s.id = ? GROUP BY s.id",
                (student_id,),
            ).fetchone()
        return dict(row) if row else None

    def create_student(
        self, name, nim, program="Teknik Informatika", note=None, student_id=None
    ):
        with self.connect() as connection:
            if student_id is None:
                rows = connection.execute("SELECT id FROM students").fetchall()
                numbers = [
                    int(match.group(1))
                    for row in rows
                    if (match := re.fullmatch(r"S(\d+)", row["id"] or ""))
                ]
                student_id = f"S{max(numbers, default=0) + 1:02d}"
            connection.execute(
                "INSERT INTO students (id, name, nim, program, note, created_at) "
                "VALUES (?, ?, ?, ?, ?, ?)",
                (student_id, name, nim, program, note, iso(now_local())),
            )
        return self.get_student(student_id)

    def update_student(self, student_id, name, nim, note=None, new_id=None):
        """Perbarui data mahasiswa; pindahkan juga relasi bila ID berubah."""
        target = new_id or student_id
        with self.connect() as connection:
            existing = connection.execute(
                "SELECT id FROM students WHERE id = ?", (student_id,)
            ).fetchone()
            if existing is None:
                return None
            # SQLite tidak memiliki ON UPDATE CASCADE pada skema lama; tunda
            # pemeriksaan FK sampai semua baris anak ikut diperbarui.
            connection.execute("PRAGMA defer_foreign_keys = ON")
            if target != student_id:
                connection.execute(
                    "UPDATE photos SET student_id = ? WHERE student_id = ?",
                    (target, student_id),
                )
                connection.execute(
                    "UPDATE attendance SET student_id = ? WHERE student_id = ?",
                    (target, student_id),
                )
            connection.execute(
                "UPDATE students SET id = ?, name = ?, nim = ?, note = ? WHERE id = ?",
                (target, name, nim, note, student_id),
            )
            if target != student_id:
                connection.execute(
                    "UPDATE photos SET filename = ? || substr(filename, length(?) + 1) "
                    "WHERE student_id = ?",
                    (target, student_id, target),
                )
        return self.get_student(target)

    def delete_student(self, student_id):
        with self.connect() as connection:
            connection.execute("DELETE FROM students WHERE id = ?", (student_id,))

    def delete_photo(self, photo_id):
        """Hapus satu foto enrollment (embedding ikut lewat FK CASCADE)."""
        with self.connect() as connection:
            row = connection.execute(
                "SELECT filename FROM photos WHERE id = ?", (photo_id,)
            ).fetchone()
            if row is None:
                return None
            connection.execute("DELETE FROM photos WHERE id = ?", (photo_id,))
            return row["filename"]

    def delete_student_photos(self, student_id):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT filename FROM photos WHERE student_id = ?", (student_id,)
            ).fetchall()
            connection.execute("DELETE FROM photos WHERE student_id = ?", (student_id,))
        return [row["filename"] for row in rows]

    # Sessions ---------------------------------------------------------

    def create_session(self, threshold, defaults):
        with self.connect() as connection:
            rows = connection.execute("SELECT id FROM sessions").fetchall()
            numbers = []
            for row in rows:
                try:
                    numbers.append(int(row["id"].split("-")[-1]))
                except (TypeError, ValueError):
                    continue
            session_id = f"SESI-{max(numbers, default=0) + 1:02d}"
            start = now_local()
            time_window = (
                f"{start.strftime('%H:%M')} - "
                f"{(start + timedelta(hours=2, minutes=30)).strftime('%H:%M')} "
                f"{defaults['timezone_label']}"
            )
            connection.execute(
                "INSERT INTO sessions (id, label, title, room, mode, class_name, "
                "time_window, threshold, engine, start_at, end_at) "
                "VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, NULL)",
                (
                    session_id,
                    defaults["label"],
                    defaults["title"],
                    defaults["room"],
                    defaults["mode"],
                    defaults["class_name"],
                    time_window,
                    threshold,
                    defaults["engine"],
                    iso(start),
                ),
            )
        return self.get_session(session_id)

    def get_session(self, session_id):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE id = ?", (session_id,)
            ).fetchone()
        return dict(row) if row else None

    def latest_session(self):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions ORDER BY start_at DESC, id DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def list_sessions(self):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT * FROM sessions ORDER BY start_at DESC, id DESC"
            ).fetchall()
        return [dict(row) for row in rows]

    def open_session(self):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT * FROM sessions WHERE end_at IS NULL ORDER BY start_at DESC LIMIT 1"
            ).fetchone()
        return dict(row) if row else None

    def reopen_session(self, session_id):
        with self.connect() as connection:
            connection.execute(
                "UPDATE sessions SET start_at = ?, end_at = NULL WHERE id = ?",
                (iso(now_local()), session_id),
            )
        return self.get_session(session_id)

    def close_session(self, session_id):
        with self.connect() as connection:
            connection.execute(
                "UPDATE sessions SET end_at = ? WHERE id = ? AND end_at IS NULL",
                (iso(now_local()), session_id),
            )
        return self.get_session(session_id)

    def update_threshold(self, session_id, threshold):
        with self.connect() as connection:
            connection.execute(
                "UPDATE sessions SET threshold = ? WHERE id = ?",
                (threshold, session_id),
            )
        return self.get_session(session_id)

    def session_count(self):
        with self.connect() as connection:
            row = connection.execute("SELECT COUNT(*) AS total FROM sessions").fetchone()
        return row["total"]

    # Enrollment -------------------------------------------------------

    def add_enrollment(self, student_id, filename, sha256, model, vector):
        with self.connect() as connection:
            photo = connection.execute(
                "INSERT INTO photos (student_id, filename, sha256, created_at) "
                "VALUES (?, ?, ?, ?)",
                (student_id, filename, sha256, iso(now_local())),
            )
            photo_id = photo.lastrowid
            connection.execute(
                "INSERT INTO embeddings (photo_id, model, dim, vector) "
                "VALUES (?, ?, ?, ?)",
                (photo_id, model, len(vector), vector.tobytes()),
            )
        return photo_id

    def gallery_rows(self):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT p.student_id, e.vector FROM embeddings e "
                "JOIN photos p ON p.id = e.photo_id "
                "ORDER BY p.student_id, p.id"
            ).fetchall()
        return [(row["student_id"], row["vector"]) for row in rows]

    # Attendance -------------------------------------------------------

    def record_attendance(self, session_id, student_id, score, method="Otomatis"):
        with self.connect() as connection:
            cursor = connection.execute(
                "INSERT OR IGNORE INTO attendance "
                "(session_id, student_id, recorded_at, score, method) "
                "VALUES (?, ?, ?, ?, ?)",
                (session_id, student_id, iso(now_local()), score, method),
            )
            if cursor.rowcount == 0:
                return None
            attendance_id = cursor.lastrowid
        return self.get_attendance(attendance_id)

    def get_attendance(self, attendance_id):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT a.*, s.name, s.nim, s.program FROM attendance a "
                "JOIN students s ON s.id = a.student_id "
                "WHERE a.id = ?",
                (attendance_id,),
            ).fetchone()
        return dict(row) if row else None

    def list_attendance(self, session_id):
        with self.connect() as connection:
            rows = connection.execute(
                "SELECT a.id, a.student_id, a.recorded_at, a.score, a.method, "
                "s.name, s.nim, s.program "
                "FROM attendance a JOIN students s ON s.id = a.student_id "
                "WHERE a.session_id = ? ORDER BY a.recorded_at, a.id",
                (session_id,),
            ).fetchall()
        return [dict(row) for row in rows]

    def find_attendance(self, session_id, student_id):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id FROM attendance WHERE session_id = ? AND student_id = ?",
                (session_id, student_id),
            ).fetchone()
        return row["id"] if row else None

    def get_attendance_by_student(self, session_id, student_id):
        attendance_id = self.find_attendance(session_id, student_id)
        if attendance_id is None:
            return None
        return self.get_attendance(attendance_id)

    def photo_exists(self, student_id, sha256):
        with self.connect() as connection:
            row = connection.execute(
                "SELECT id FROM photos WHERE student_id = ? AND sha256 = ?",
                (student_id, sha256),
            ).fetchone()
        return row is not None

    def remove_attendance(self, attendance_id):
        with self.connect() as connection:
            connection.execute("DELETE FROM attendance WHERE id = ?", (attendance_id,))

    def set_manual_attendance(self, session_id, student_id, present):
        if present:
            return self.record_attendance(session_id, student_id, None, "Koreksi")
        existing = self.find_attendance(session_id, student_id)
        if existing is not None:
            self.remove_attendance(existing)
        return None
