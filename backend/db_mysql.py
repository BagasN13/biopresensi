"""Implementasi MySQL/MariaDB untuk BioPresensi.

Antarmuka kelas ini sama dengan `db.Database` (SQLite) sehingga `app.py` dapat
memilih engine lewat `DB_ENGINE`. Timestamp disimpan sebagai DATETIME dan
dikembalikan sebagai string ISO (dengan offset lokal) agar serializer frontend
tidak berubah.
"""

import re
from contextlib import contextmanager
from datetime import datetime, timedelta
from pathlib import Path

import pymysql
from pymysql.cursors import DictCursor

from db import SEED_STUDENTS, iso, now_local, student_sort_key

SCHEMA_PATH = Path(__file__).resolve().parent / "migrations" / "001_init.sql"

IntegrityError = pymysql.err.IntegrityError


def _db_time(moment):
    """Format waktu lokal untuk kolom DATETIME (tanpa offset)."""
    return moment.strftime("%Y-%m-%d %H:%M:%S")


def _schema_statements():
    sql = SCHEMA_PATH.read_text(encoding="utf-8-sig")
    cleaned = [
        line for line in sql.splitlines() if not line.strip().startswith("--")
    ]
    joined = "\n".join(cleaned)
    return [statement.strip() for statement in joined.split(";") if statement.strip()]


class MySqlDatabase:
    engine = "mysql"

    def __init__(self, config):
        self.host = config.DB_HOST
        self.port = int(config.DB_PORT)
        self.user = config.DB_USER
        self.password = config.DB_PASSWORD
        self.database = config.DB_NAME
        try:
            self._ensure_database()
            self.initialize()
        except pymysql.err.OperationalError as error:
            raise RuntimeError(
                "MySQL tidak dapat dihubungi "
                f"({self.host}:{self.port}/{self.database}). Jalankan MySQL dari "
                "XAMPP Control Panel dan periksa DB_HOST/DB_USER/DB_PASSWORD di "
                f"backend/.env. Detail: {error}"
            ) from error

    def _ensure_database(self):
        connection = self._connect(with_database=False)
        safe_name = self.database.replace("`", "``")
        try:
            with connection.cursor() as cursor:
                cursor.execute(
                    f"CREATE DATABASE IF NOT EXISTS `{safe_name}` "
                    "CHARACTER SET utf8mb4 COLLATE utf8mb4_general_ci"
                )
            connection.commit()
        finally:
            connection.close()

    def _connect(self, with_database=True):
        return pymysql.connect(
            host=self.host,
            port=self.port,
            user=self.user,
            password=self.password,
            database=self.database if with_database else None,
            charset="utf8mb4",
            cursorclass=DictCursor,
            autocommit=False,
        )

    @contextmanager
    def connect(self):
        connection = self._connect()
        try:
            yield connection
            connection.commit()
        except Exception:
            connection.rollback()
            raise
        finally:
            connection.close()

    @staticmethod
    def _row(row):
        if row is None:
            return None
        for key, value in row.items():
            if isinstance(value, datetime):
                # DATETIME MySQL tidak menyimpan zona waktu; anggap waktu lokal.
                row[key] = iso(value.astimezone())
        return row

    def initialize(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                for statement in _schema_statements():
                    cursor.execute(statement)
                cursor.execute("SELECT COUNT(*) AS total FROM students")
                if cursor.fetchone()["total"] == 0:
                    created_at = _db_time(now_local())
                    cursor.executemany(
                        "INSERT INTO students (id, name, nim, program, note, created_at) "
                        "VALUES (%s, %s, %s, %s, %s, %s)",
                        [(*student, created_at) for student in SEED_STUDENTS],
                    )

    # Students ---------------------------------------------------------

    def list_students(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT s.id, s.name, s.nim, s.program, s.note, "
                    "COUNT(p.id) AS photos "
                    "FROM students s LEFT JOIN photos p ON p.student_id = s.id "
                    "GROUP BY s.id, s.name, s.nim, s.program, s.note "
                    "ORDER BY s.id"
                )
                rows = [self._row(row) for row in cursor.fetchall()]
        return sorted(rows, key=lambda row: student_sort_key(row["id"]))

    def get_student(self, student_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT s.id, s.name, s.nim, s.program, s.note, "
                    "COUNT(p.id) AS photos "
                    "FROM students s LEFT JOIN photos p ON p.student_id = s.id "
                    "WHERE s.id = %s "
                    "GROUP BY s.id, s.name, s.nim, s.program, s.note",
                    (student_id,),
                )
                return self._row(cursor.fetchone())

    def create_student(
        self, name, nim, program="Teknik Informatika", note=None, student_id=None
    ):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                if student_id is None:
                    cursor.execute("SELECT id FROM students")
                    numbers = []
                    for row in cursor.fetchall():
                        match = re.fullmatch(r"S(\d+)", row["id"] or "")
                        if match:
                            numbers.append(int(match.group(1)))
                    student_id = f"S{max(numbers, default=0) + 1:02d}"
                cursor.execute(
                    "INSERT INTO students (id, name, nim, program, note, created_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s)",
                    (student_id, name, nim, program, note, _db_time(now_local())),
                )
        return self.get_student(student_id)

    def update_student(self, student_id, name, nim, note=None, new_id=None):
        """Perbarui data mahasiswa; ID anak ikut berubah lewat ON UPDATE CASCADE."""
        target = new_id or student_id
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM students WHERE id = %s", (student_id,)
                )
                if cursor.fetchone() is None:
                    return None
                cursor.execute(
                    "UPDATE students SET id = %s, name = %s, nim = %s, note = %s "
                    "WHERE id = %s",
                    (target, name, nim, note, student_id),
                )
                if target != student_id:
                    cursor.execute(
                        "UPDATE photos SET filename = CONCAT(%s, SUBSTRING(filename, "
                        "CHAR_LENGTH(%s) + 1)) WHERE student_id = %s",
                        (target, student_id, target),
                    )
        return self.get_student(target)

    def delete_student(self, student_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM students WHERE id = %s", (student_id,))

    def delete_photo(self, photo_id):
        """Hapus satu foto enrollment (embedding ikut lewat FK CASCADE)."""
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT filename FROM photos WHERE id = %s", (photo_id,)
                )
                row = cursor.fetchone()
                if row is None:
                    return None
                cursor.execute("DELETE FROM photos WHERE id = %s", (photo_id,))
                return row["filename"]

    def delete_student_photos(self, student_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT filename FROM photos WHERE student_id = %s", (student_id,)
                )
                filenames = [row["filename"] for row in cursor.fetchall()]
                cursor.execute(
                    "DELETE FROM photos WHERE student_id = %s", (student_id,)
                )
        return filenames

    # Sessions ---------------------------------------------------------

    def create_session(self, threshold, defaults):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT id FROM sessions")
                numbers = []
                for row in cursor.fetchall():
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
                cursor.execute(
                    "INSERT INTO sessions (id, label, title, room, mode, class_name, "
                    "time_window, threshold, engine, start_at, end_at) "
                    "VALUES (%s, %s, %s, %s, %s, %s, %s, %s, %s, %s, NULL)",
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
                        _db_time(start),
                    ),
                )
        return self.get_session(session_id)

    def get_session(self, session_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT * FROM sessions WHERE id = %s", (session_id,))
                return self._row(cursor.fetchone())

    def latest_session(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM sessions ORDER BY start_at DESC, id DESC LIMIT 1"
                )
                return self._row(cursor.fetchone())

    def list_sessions(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM sessions ORDER BY start_at DESC, id DESC"
                )
                return [self._row(row) for row in cursor.fetchall()]

    def open_session(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT * FROM sessions WHERE end_at IS NULL "
                    "ORDER BY start_at DESC LIMIT 1"
                )
                return self._row(cursor.fetchone())

    def reopen_session(self, session_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE sessions SET start_at = %s, end_at = NULL WHERE id = %s",
                    (_db_time(now_local()), session_id),
                )
        return self.get_session(session_id)

    def close_session(self, session_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE sessions SET end_at = %s "
                    "WHERE id = %s AND end_at IS NULL",
                    (_db_time(now_local()), session_id),
                )
        return self.get_session(session_id)

    def update_threshold(self, session_id, threshold):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "UPDATE sessions SET threshold = %s WHERE id = %s",
                    (threshold, session_id),
                )
        return self.get_session(session_id)

    def session_count(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("SELECT COUNT(*) AS total FROM sessions")
                return cursor.fetchone()["total"]

    # Enrollment -------------------------------------------------------

    def add_enrollment(self, student_id, filename, sha256, model, vector):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT INTO photos (student_id, filename, sha256, created_at) "
                    "VALUES (%s, %s, %s, %s)",
                    (student_id, filename, sha256, _db_time(now_local())),
                )
                photo_id = cursor.lastrowid
                cursor.execute(
                    "INSERT INTO embeddings (photo_id, model, dim, vector) "
                    "VALUES (%s, %s, %s, %s)",
                    (photo_id, model, len(vector), vector.tobytes()),
                )
        return photo_id

    def gallery_rows(self):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT p.student_id, e.vector FROM embeddings e "
                    "JOIN photos p ON p.id = e.photo_id "
                    "ORDER BY p.student_id, p.id"
                )
                return [
                    (row["student_id"], bytes(row["vector"]))
                    for row in cursor.fetchall()
                ]

    # Attendance -------------------------------------------------------

    def record_attendance(self, session_id, student_id, score, method="Otomatis"):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "INSERT IGNORE INTO attendance "
                    "(session_id, student_id, recorded_at, score, method) "
                    "VALUES (%s, %s, %s, %s, %s)",
                    (
                        session_id,
                        student_id,
                        _db_time(now_local()),
                        score,
                        method,
                    ),
                )
                if cursor.rowcount == 0:
                    return None
                attendance_id = cursor.lastrowid
        return self.get_attendance(attendance_id)

    def get_attendance(self, attendance_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT a.*, s.name, s.nim, s.program FROM attendance a "
                    "JOIN students s ON s.id = a.student_id "
                    "WHERE a.id = %s",
                    (attendance_id,),
                )
                return self._row(cursor.fetchone())

    def list_attendance(self, session_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT a.id, a.student_id, a.recorded_at, a.score, a.method, "
                    "s.name, s.nim, s.program "
                    "FROM attendance a JOIN students s ON s.id = a.student_id "
                    "WHERE a.session_id = %s ORDER BY a.recorded_at, a.id",
                    (session_id,),
                )
                return [self._row(row) for row in cursor.fetchall()]

    def find_attendance(self, session_id, student_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM attendance WHERE session_id = %s AND student_id = %s",
                    (session_id, student_id),
                )
                row = cursor.fetchone()
                return row["id"] if row else None

    def get_attendance_by_student(self, session_id, student_id):
        attendance_id = self.find_attendance(session_id, student_id)
        if attendance_id is None:
            return None
        return self.get_attendance(attendance_id)

    def photo_exists(self, student_id, sha256):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute(
                    "SELECT id FROM photos WHERE student_id = %s AND sha256 = %s LIMIT 1",
                    (student_id, sha256),
                )
                return cursor.fetchone() is not None

    def remove_attendance(self, attendance_id):
        with self.connect() as connection:
            with connection.cursor() as cursor:
                cursor.execute("DELETE FROM attendance WHERE id = %s", (attendance_id,))

    def set_manual_attendance(self, session_id, student_id, present):
        if present:
            return self.record_attendance(session_id, student_id, None, "Koreksi")
        existing = self.find_attendance(session_id, student_id)
        if existing is not None:
            self.remove_attendance(existing)
        return None
