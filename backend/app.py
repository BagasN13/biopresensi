import atexit
import csv
import hashlib
import io
import json
import logging
import os
import re
import sqlite3
import uuid
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np
from flask import Flask, Response, abort, jsonify, request, send_from_directory
from werkzeug.exceptions import HTTPException

from camera import CameraCatalog, CameraWorker, device_label
from config import Config
from db import Database, initials, now_local
from db_mysql import IntegrityError as MySqlIntegrityError
from db_mysql import MySqlDatabase
from face_pipeline import FacePipeline
from matcher import Gallery

LOGGER = logging.getLogger(__name__)

INTEGRITY_ERRORS = (sqlite3.IntegrityError, MySqlIntegrityError)

ENROLLMENT_PATTERN = re.compile(r"^S(\d{2})_[a-z]+_[a-z]+_[12]\.jpg$")
NIM_PATTERN = re.compile(r"^\d{6,20}$")
QUALITY_MESSAGES = {
    "wajah_terlalu_kecil": "Wajah terlalu kecil; ambil foto lebih dekat.",
    "buram": "Foto buram; ulangi dengan kamera stabil.",
    "terlalu_gelap": "Foto terlalu gelap; tambahkan cahaya.",
    "terlalu_terang": "Foto terlalu terang; kurangi cahaya.",
    "ok": "ok",
}


def serialize_student(row):
    if not row:
        return None
    return {
        "id": row["id"],
        "name": row["name"],
        "initials": initials(row["name"]),
        "nim": row["nim"],
        "program": row["program"],
        "photos": int(row.get("photos", 0)),
        "note": row["note"],
    }


def serialize_session(row, config):
    if not row:
        return None
    start = datetime.fromisoformat(row["start_at"])
    end = datetime.fromisoformat(row["end_at"]) if row["end_at"] else None
    seconds = int(((end or now_local()) - start).total_seconds())
    return {
        "id": row["id"],
        "label": row["label"],
        "timeWindow": row["time_window"],
        "title": row["title"],
        "room": row["room"],
        "mode": row["mode"],
        "className": row["class_name"],
        "lecturer": config.LECTURER_NAME,
        "lecturerRole": config.LECTURER_ROLE,
        "startClock": f"{start.strftime('%H:%M:%S')} {config.TIMEZONE_LABEL}",
        "elapsedSec": max(0, seconds),
        "open": end is None,
        "threshold": float(row["threshold"]),
        "engine": row["engine"],
    }


def serialize_attendance(row):
    if not row:
        return None
    recorded = datetime.fromisoformat(row["recorded_at"])
    return {
        "id": row["id"],
        "studentId": row["student_id"],
        "name": row["name"],
        "nim": row["nim"],
        "program": row["program"],
        "initials": initials(row["name"]),
        "time": recorded.strftime("%H:%M:%S"),
        "recordedAt": row["recorded_at"],
        "score": None if row["score"] is None else round(float(row["score"]), 3),
        "method": row["method"],
    }


def session_defaults(index, config):
    return {
        "label": f"PERTEMUAN {index}",
        "title": f"Pertemuan {index} — Absensi Kelas",
        "room": "Ruang E-204",
        "mode": "Open-Set 1:N Verification",
        "class_name": "Kelas E-1",
        "engine": "YuNet + SFace Biometric",
        "timezone_label": config.TIMEZONE_LABEL,
    }


def json_body():
    payload = request.get_json(silent=True)
    return payload if isinstance(payload, dict) else {}


def text_field(payload, key, default, max_length):
    value = payload.get(key, default)
    if not isinstance(value, str):
        raise ValueError(f"{key} harus berupa teks")
    value = value.strip()
    if not value:
        value = default
    if len(value) > max_length:
        raise ValueError(f"{key} terlalu panjang (maksimal {max_length} karakter)")
    return value


def parse_threshold(value):
    try:
        threshold = float(value)
    except (TypeError, ValueError):
        raise ValueError("Threshold harus berupa angka")
    if not 0.4 <= threshold <= 0.85:
        raise ValueError("Threshold harus di antara 0.40 dan 0.85")
    return round(threshold, 3)


def csv_safe(value):
    text = "" if value is None else str(value)
    if text[:1] in {"=", "+", "-", "@"}:
        return "'" + text
    return text


def read_evaluation(path):
    if not path.exists():
        return {
            "available": False,
            "message": "Belum ada laporan evaluasi. Jalankan backend/evaluate.py.",
            "rank1": None,
            "far": None,
            "frr": None,
            "eer": None,
            "perCondition": [],
            "ablation": [],
        }
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError):
        LOGGER.exception("Gagal membaca laporan evaluasi")
        return {
            "available": False,
            "message": "Laporan evaluasi tidak dapat dibaca.",
            "rank1": None,
            "far": None,
            "frr": None,
            "eer": None,
            "perCondition": [],
            "ablation": [],
        }
    return {**data, "available": True}


def create_app(config=Config):
    logging.basicConfig(level=logging.INFO)
    config.ensure_dirs()

    app = Flask(__name__)
    app.config["MAX_CONTENT_LENGTH"] = config.MAX_UPLOAD_MB * 1024 * 1024
    app.config["SECRET_KEY"] = config.SECRET_KEY
    app.config["JSON_SORT_KEYS"] = False

    if getattr(config, "DB_ENGINE", "sqlite").lower() == "mysql":
        database = MySqlDatabase(config)
        LOGGER.info(
            "Database: MySQL %s:%s/%s",
            config.DB_HOST,
            config.DB_PORT,
            config.DB_NAME,
        )
    else:
        database = Database(config.DB_PATH)
        LOGGER.info("Database: SQLite %s", config.DB_PATH)
    gallery = Gallery(database)

    pipeline = None
    try:
        pipeline = FacePipeline(
            config.MODELS_DIR,
            detection_score=config.DETECTION_SCORE,
            min_face_px=config.MIN_FACE_PX,
            blur_threshold=config.BLUR_THRESHOLD,
            brightness_min=config.BRIGHTNESS_MIN,
            brightness_max=config.BRIGHTNESS_MAX,
        )
    except Exception:
        LOGGER.exception("Pipeline wajah tidak dapat dimuat; stream tetap berjalan")

    def on_recognized(student_id, score):
        session = database.open_session()
        student = database.get_student(student_id)
        if not session or not student:
            return None
        database.record_attendance(
            session["id"], student_id, round(float(score), 4), "Otomatis"
        )
        return student["name"]

    def current_threshold():
        session = database.open_session()
        return float(session["threshold"]) if session else config.FACE_THRESHOLD

    camera = CameraWorker(
        index=config.CAMERA_INDEX,
        width=config.CAMERA_WIDTH,
        height=config.CAMERA_HEIGHT,
        stream_fps=config.CAMERA_FPS,
        recognition_interval=config.RECOGNITION_INTERVAL,
        pipeline=pipeline,
        gallery=gallery,
        threshold_provider=current_threshold,
        on_recognized=on_recognized,
        name_provider=device_label,
    )

    catalog = CameraCatalog(
        max_index=max(5, config.CAMERA_INDEX + 1),
        status_provider=camera.status,
    )

    app.extensions["biopresensi"] = {
        "db": database,
        "gallery": gallery,
        "pipeline": pipeline,
        "camera": camera,
        "catalog": catalog,
        "config": config,
    }

    if database.session_count() == 0:
        created = database.create_session(
            config.FACE_THRESHOLD, session_defaults(1, config)
        )
        database.close_session(created["id"])

    if config.CAMERA_ENABLED and database.open_session():
        camera.start()

    atexit.register(camera.stop)

    # Helpers ---------------------------------------------------------

    def require_session(session_id):
        session = database.get_session(session_id)
        if not session:
            abort(404)
        return session

    def require_student(student_id):
        student = database.get_student(student_id)
        if not student:
            abort(404)
        return student

    def api_error(message, status=400, **extra):
        return jsonify({"error": message, **extra}), status

    # API -------------------------------------------------------------

    @app.get("/api/health")
    def health():
        return jsonify(
            {
                "status": "ok",
                "students": len(database.list_students()),
                "pipeline": bool(pipeline),
                "camera": camera.status(),
            }
        )

    @app.get("/api/app-data")
    def app_data():
        session_row = database.open_session() or database.latest_session()
        session = serialize_session(session_row, config)
        attendance = (
            [serialize_attendance(row) for row in database.list_attendance(session_row["id"])]
            if session_row
            else []
        )
        return jsonify(
            {
                "session": session,
                "students": [serialize_student(row) for row in database.list_students()],
                "attendance": attendance,
                "reserveSubjects": [],
                "evaluation": read_evaluation(config.EVALUATION_PATH),
            }
        )

    @app.get("/api/students")
    def list_students():
        return jsonify(
            {"students": [serialize_student(row) for row in database.list_students()]}
        )

    @app.get("/api/students/<student_id>")
    def get_student(student_id):
        return jsonify({"student": serialize_student(require_student(student_id))})

    @app.post("/api/students")
    def create_student():
        payload = json_body()
        try:
            name = text_field(payload, "name", "", 100)
            nim = text_field(payload, "nim", "", 20)
            program = text_field(payload, "program", "Teknik Informatika", 100)
            note = payload.get("note")
            if not name or len(name) < 2:
                return api_error("Nama mahasiswa wajib diisi")
            if not NIM_PATTERN.fullmatch(nim):
                return api_error("NIM harus berupa 6-20 digit angka")
            if note is not None:
                if not isinstance(note, str):
                    return api_error("Catatan harus berupa teks")
                note = note.strip()[:100] or None
        except ValueError as error:
            return api_error(str(error))

        try:
            student = database.create_student(name, nim, program, note)
        except INTEGRITY_ERRORS:
            return api_error("NIM sudah terdaftar", 409)
        return jsonify({"student": serialize_student(student)}), 201

    @app.post("/api/students/<student_id>/enroll")
    def enroll_student(student_id):
        require_student(student_id)
        if pipeline is None:
            return api_error("Pipeline wajah tidak tersedia", 503)

        upload = request.files.get("file")
        if not upload or not upload.filename:
            return api_error("Berkas foto wajib diunggah")

        filename = upload.filename
        if "/" in filename or "\\" in filename:
            return api_error("Nama berkas tidak valid")
        match = ENROLLMENT_PATTERN.fullmatch(filename)
        if not match:
            return api_error(
                "Nama berkas harus mengikuti pola S01_ekspresi_netral_1.jpg"
            )
        if f"S{match.group(1)}" != student_id:
            return api_error("Kode subjek pada nama berkas tidak sesuai mahasiswa")

        raw = upload.read()
        if not raw.startswith(b"\xff\xd8\xff"):
            return api_error("Berkas harus berupa JPEG yang valid")

        image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            return api_error("Gambar tidak dapat dibaca")
        height, width = image.shape[:2]
        if width < 640 or height < 480:
            return api_error("Resolusi minimal 640 × 480 piksel")

        faces = pipeline.detect(image)
        if len(faces) != 1:
            return api_error("Foto enrollment harus memuat tepat satu wajah")
        quality_ok, reason = pipeline.quality_check(image, faces[0])
        if not quality_ok:
            return api_error(QUALITY_MESSAGES.get(reason, "Kualitas foto belum memenuhi syarat"))

        embedding = pipeline.embedding(image, faces[0])
        if embedding is None:
            return api_error("Embedding wajah gagal dibuat")

        digest = hashlib.sha256(raw).hexdigest()
        if database.photo_exists(student_id, digest):
            return api_error("Foto ini sudah pernah diunggah", 409)

        student_dir = config.ENROLLMENT_DIR / student_id
        student_dir.mkdir(parents=True, exist_ok=True)
        stored_name = f"{uuid.uuid4().hex}.jpg"
        stored_path = student_dir / stored_name
        # Simpan ulang JPEG agar metadata EXIF (termasuk lokasi) tidak tersimpan.
        encoded_ok, sanitized = cv2.imencode(
            ".jpg", image, [int(cv2.IMWRITE_JPEG_QUALITY), 92]
        )
        if not encoded_ok:
            return api_error("Gambar tidak dapat disimpan")
        stored_path.write_bytes(sanitized.tobytes())

        try:
            photo_id = database.add_enrollment(
                student_id,
                f"{student_id}/{stored_name}",
                digest,
                pipeline.model_name,
                embedding,
            )
        except INTEGRITY_ERRORS:
            stored_path.unlink(missing_ok=True)
            return api_error("Foto ini sudah pernah diunggah", 409)
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise

        gallery.invalidate()
        return (
            jsonify(
                {
                    "student": serialize_student(database.get_student(student_id)),
                    "photo": {
                        "id": photo_id,
                        "faceScore": round(float(faces[0][-1]), 4),
                    },
                }
            ),
            201,
        )

    @app.get("/api/sessions")
    def list_sessions():
        return jsonify(
            {
                "sessions": [
                    serialize_session(row, config) for row in database.list_sessions()
                ]
            }
        )

    @app.get("/api/sessions/<session_id>")
    def get_session(session_id):
        return jsonify(
            {"session": serialize_session(require_session(session_id), config)}
        )

    @app.post("/api/sessions")
    def create_session():
        if database.open_session():
            return api_error(
                "Masih ada sesi aktif; tutup sesi tersebut terlebih dahulu",
                409,
                session=serialize_session(database.open_session(), config),
            )
        payload = json_body()
        try:
            threshold = parse_threshold(payload.get("threshold", config.FACE_THRESHOLD))
            index = database.session_count() + 1
            defaults = session_defaults(index, config)
            defaults["label"] = text_field(payload, "label", defaults["label"], 40)
            defaults["title"] = text_field(payload, "title", defaults["title"], 120)
            defaults["room"] = text_field(payload, "room", defaults["room"], 60)
            defaults["mode"] = text_field(payload, "mode", defaults["mode"], 60)
            defaults["class_name"] = text_field(
                payload, "className", defaults["class_name"], 40
            )
        except ValueError as error:
            return api_error(str(error))

        session_row = database.create_session(threshold, defaults)
        catalog.invalidate()
        if config.CAMERA_ENABLED:
            camera.start()
        return (
            jsonify({"session": serialize_session(session_row, config)}),
            201,
        )

    @app.post("/api/sessions/<session_id>/close")
    def close_session(session_id):
        require_session(session_id)
        session_row = database.close_session(session_id)
        camera.stop()
        catalog.invalidate()
        return jsonify({"session": serialize_session(session_row, config)})

    @app.post("/api/sessions/<session_id>/open")
    def open_session(session_id):
        require_session(session_id)
        active = database.open_session()
        if active and active["id"] != session_id:
            return api_error(
                "Masih ada sesi lain yang aktif",
                409,
                session=serialize_session(active, config),
            )
        session_row = database.reopen_session(session_id)
        catalog.invalidate()
        if config.CAMERA_ENABLED:
            camera.start()
        return jsonify({"session": serialize_session(session_row, config)})

    @app.patch("/api/sessions/<session_id>")
    def update_session(session_id):
        require_session(session_id)
        payload = json_body()
        if "threshold" not in payload:
            return api_error("Tidak ada perubahan yang dikirim")
        try:
            threshold = parse_threshold(payload["threshold"])
        except ValueError as error:
            return api_error(str(error))
        session_row = database.update_threshold(session_id, threshold)
        return jsonify({"session": serialize_session(session_row, config)})

    @app.get("/api/sessions/<session_id>/attendance")
    def get_attendance(session_id):
        require_session(session_id)
        return jsonify(
            {
                "attendance": [
                    serialize_attendance(row)
                    for row in database.list_attendance(session_id)
                ]
            }
        )

    @app.post("/api/sessions/<session_id>/attendance")
    def set_attendance(session_id):
        require_session(session_id)
        payload = json_body()
        student_id = payload.get("student_id") or payload.get("studentId")
        status = payload.get("status")
        if not student_id:
            return api_error("student_id wajib diisi")
        if status not in {"Hadir", "Absen"}:
            return api_error("status harus Hadir atau Absen")
        require_student(student_id)

        database.set_manual_attendance(session_id, student_id, status == "Hadir")
        return jsonify(
            {
                "attendance": [
                    serialize_attendance(row)
                    for row in database.list_attendance(session_id)
                ]
            }
        )

    @app.patch("/api/sessions/<session_id>/attendance/<student_id>")
    def patch_student_attendance(session_id, student_id):
        require_session(session_id)
        require_student(student_id)
        payload = json_body()
        status = payload.get("status")
        if status not in {"Hadir", "Absen"}:
            return api_error("status harus Hadir atau Absen")
        database.set_manual_attendance(session_id, student_id, status == "Hadir")
        return jsonify({"ok": True})

    @app.patch("/api/attendance/<int:attendance_id>")
    def patch_attendance(attendance_id):
        record = database.get_attendance(attendance_id)
        if not record:
            return api_error("Data presensi tidak ditemukan", 404)
        status = json_body().get("status")
        if status not in {"Hadir", "Absen"}:
            return api_error("status harus Hadir atau Absen")
        if status == "Absen":
            database.remove_attendance(attendance_id)
        return jsonify({"ok": True})

    @app.get("/api/sessions/<session_id>/export.csv")
    def export_csv(session_id):
        require_session(session_id)
        students = database.list_students()
        attendance = {
            row["student_id"]: row
            for row in database.list_attendance(session_id)
        }

        output = io.StringIO()
        output.write("\ufeff")
        writer = csv.writer(output)
        writer.writerow(
            ["NIM", "Nama", "Kode Subjek", "Waktu", "Skor", "Metode", "Status"]
        )
        for student in students:
            record = attendance.get(student["id"])
            writer.writerow(
                [
                    csv_safe(student["nim"]),
                    csv_safe(student["name"]),
                    csv_safe(student["id"]),
                    csv_safe(
                        datetime.fromisoformat(record["recorded_at"]).strftime(
                            "%Y-%m-%d %H:%M:%S"
                        )
                        if record
                        else ""
                    ),
                    "" if not record or record["score"] is None
                    else f'{float(record["score"]):.3f}',
                    csv_safe(record["method"]) if record else "",
                    "Hadir" if record else "Absen",
                ]
            )

        return Response(
            output.getvalue(),
            mimetype="text/csv; charset=utf-8",
            headers={
                "Content-Disposition": f"attachment; filename=rekap_{session_id}.csv"
            },
        )

    @app.get("/api/cameras")
    def list_cameras():
        return jsonify(catalog.snapshot())

    @app.patch("/api/camera")
    def select_camera():
        payload = json_body()
        try:
            index = int(payload.get("index"))
        except (TypeError, ValueError):
            return api_error("Index kamera harus berupa angka")
        if not 0 <= index <= 9:
            return api_error("Index kamera harus di antara 0 dan 9")

        camera.set_index(index)
        if config.CAMERA_ENABLED and database.open_session():
            camera.start()
        catalog.invalidate()
        status = camera.status()
        status["enabled"] = config.CAMERA_ENABLED
        return jsonify(status)

    @app.get("/api/camera/stream")
    def camera_stream():
        response = Response(
            camera.mjpeg(), mimetype="multipart/x-mixed-replace; boundary=frame"
        )
        response.headers["Cache-Control"] = "no-store"
        return response

    @app.get("/api/camera/status")
    def camera_status():
        status = camera.status()
        status["enabled"] = config.CAMERA_ENABLED
        return jsonify(status)

    @app.get("/api/evaluation")
    def evaluation():
        return jsonify(read_evaluation(config.EVALUATION_PATH))

    # Frontend --------------------------------------------------------

    dist = config.FRONTEND_DIST
    if dist.exists():
        index_file = dist / "index.html"

        @app.get("/")
        def serve_index():
            return send_from_directory(dist, "index.html")

        @app.get("/<path:path>")
        def serve_frontend(path):
            if path.startswith("api/"):
                abort(404)
            target = dist / path
            if target.is_file():
                return send_from_directory(dist, path)
            if index_file.is_file():
                return send_from_directory(dist, "index.html")
            abort(404)
    else:

        @app.get("/")
        def api_root():
            return jsonify(
                {
                    "name": "BioPresensi API",
                    "message": "Frontend belum dibangun. Jalankan npm run build di frontend/.",
                }
            )

    # Errors and headers ----------------------------------------------

    @app.errorhandler(HTTPException)
    def handle_http_error(error):
        if request.path.startswith("/api/"):
            return jsonify({"error": error.description}), error.code
        return error

    @app.errorhandler(Exception)
    def handle_unexpected(error):
        LOGGER.exception("Unhandled error")
        if request.path.startswith("/api/"):
            return jsonify({"error": "Terjadi kesalahan pada server"}), 500
        return "Terjadi kesalahan pada server", 500

    @app.after_request
    def security_headers(response):
        response.headers.setdefault("X-Content-Type-Options", "nosniff")
        response.headers.setdefault("X-Frame-Options", "DENY")
        response.headers.setdefault("Referrer-Policy", "no-referrer")
        response.headers.setdefault(
            "Permissions-Policy", "camera=(self), microphone=()"
        )
        if request.path.startswith("/api/") and request.path != "/api/camera/stream":
            response.headers.setdefault("Cache-Control", "no-store")
        if not app.debug:
            response.headers.setdefault(
                "Content-Security-Policy",
                "default-src 'self'; script-src 'self'; "
                "style-src 'self' 'unsafe-inline' https://fonts.googleapis.com; "
                "font-src 'self' https://fonts.gstatic.com; "
                "img-src 'self' data: blob:; connect-src 'self'; "
                "frame-ancestors 'none'; base-uri 'self'; form-action 'self'",
            )
        return response

    return app


if __name__ == "__main__":
    application = create_app()
    application.run(
        host="127.0.0.1",
        port=int(os.getenv("PORT", "5000")),
        debug=False,
        threaded=True,
    )
