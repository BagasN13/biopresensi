import atexit
import csv
import hashlib
import io
import json
import logging
import os
import re
import shutil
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

STUDENT_ID_PATTERN = re.compile(r"^(?=.*[A-Za-z0-9])[A-Za-z0-9-]{1,16}$")
NIM_PATTERN = re.compile(r"^(?:\d{6,20}|-)$")
ENROLLMENT_PATTERN = re.compile(
    r"^([A-Za-z0-9-]{1,16})_[A-Za-z0-9]+_[A-Za-z0-9]+_[12]\.jpg$"
)
MAX_BATCH_PHOTOS = 25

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


class RequestError(Exception):
    def __init__(self, message, status=400):
        super().__init__(message)
        self.message = message
        self.status = status


class PhotoValidationError(Exception):
    """Foto gagal validasi; ``kind`` untuk label status per sampel di UI."""

    def __init__(self, message, kind="invalid_file", status=400):
        super().__init__(message)
        self.message = message
        self.kind = kind
        self.status = status


def _cell_text(value):
    if value is None:
        return ""
    if isinstance(value, float) and value.is_integer():
        return str(int(value))
    return str(value).strip()


def parse_student_sheet(workbook):
    """Baca daftar mahasiswa dari sheet pertama berkas Excel kelas."""
    sheet = workbook[workbook.sheetnames[0]]
    columns = None
    pending = []
    next_number = 0

    for values in sheet.iter_rows(values_only=True):
        cells = [_cell_text(value) for value in values]
        if columns is None:
            lowered = [cell.lower() for cell in cells]
            if any(cell == "nim" for cell in lowered) and any(
                "nama" in cell for cell in lowered
            ):
                nim_col = next(i for i, cell in enumerate(lowered) if cell == "nim")
                name_col = next(i for i, cell in enumerate(lowered) if "nama" in cell)
                id_col = next(
                    (
                        i
                        for i, cell in enumerate(lowered)
                        if cell == "id"
                        or cell.startswith("id_")
                        or cell.startswith("id ")
                    ),
                    None,
                )
                columns = (nim_col, name_col, id_col)
            continue

        nim_col, name_col, id_col = columns
        name = cells[name_col] if name_col < len(cells) else ""
        if not name:
            continue
        raw_nim = cells[nim_col] if nim_col < len(cells) else ""
        nim = re.sub(r"\D", "", raw_nim) or "-"
        raw_id = ""
        if id_col is not None and id_col < len(cells):
            raw_id = cells[id_col].strip().upper()
        match = re.fullmatch(r"ID-(\d+)", raw_id)
        if match:
            next_number = max(next_number, int(match.group(1)))
        pending.append(
            {
                "name": name,
                "nim": nim,
                "raw_id": raw_id,
                "valid": bool(match),
            }
        )

    if columns is None:
        return []

    records = []
    used_ids = set()
    for row in pending:
        candidate = row["raw_id"]
        assigned = False
        if not row["valid"] or candidate in used_ids:
            next_number += 1
            candidate = f"ID-{next_number}"
            assigned = True
        used_ids.add(candidate)
        records.append(
            {
                "id": candidate,
                "name": row["name"],
                "nim": row["nim"],
                "assigned": assigned,
            }
        )
    return records


def move_enrollment_dir(config, old_id, new_id):
    """Pindahkan folder foto saat ID subjek berubah."""
    source = config.ENROLLMENT_DIR / old_id
    target = config.ENROLLMENT_DIR / new_id
    if source == target or not source.exists():
        return
    target.mkdir(parents=True, exist_ok=True)
    for item in list(source.iterdir()):
        destination = target / item.name
        if destination.exists():
            if destination.is_dir():
                shutil.rmtree(destination, ignore_errors=True)
            else:
                destination.unlink(missing_ok=True)
        shutil.move(str(item), str(destination))
    shutil.rmtree(source, ignore_errors=True)


def create_app(config=Config):
    logging.basicConfig(level=logging.INFO)
    config.ensure_dirs()

    app = Flask(__name__)
    # Batas total formulir: enrollment batch berisi banyak foto, sedangkan
    # batas per foto diperiksa di analyze_photo (maks. MAX_UPLOAD_MB per berkas).
    app.config["MAX_CONTENT_LENGTH"] = (
        config.MAX_UPLOAD_MB * 1024 * 1024 * MAX_BATCH_PHOTOS
    )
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

    @app.errorhandler(RequestError)
    def handle_request_error(error):
        return api_error(error.message, error.status)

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
            student_id = payload.get("id")
            if student_id is not None:
                if not isinstance(student_id, str):
                    return api_error("Kode subjek harus berupa teks")
                student_id = student_id.strip().upper()
                if not STUDENT_ID_PATTERN.fullmatch(student_id):
                    return api_error(
                        "Kode subjek 1-16 karakter: huruf, angka, atau tanda hubung"
                    )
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
            student = database.create_student(
                name, nim, program, note, student_id=student_id or None
            )
        except INTEGRITY_ERRORS:
            return api_error("ID atau NIM sudah terdaftar", 409)
        return jsonify({"student": serialize_student(student)}), 201

    @app.patch("/api/students/<student_id>")
    def update_student(student_id):
        current = require_student(student_id)
        payload = json_body()
        if not any(key in payload for key in ("id", "name", "nim", "note")):
            return api_error("Tidak ada perubahan yang dikirim")

        name = current["name"]
        nim = current["nim"]
        note = current["note"]
        new_id = current["id"]
        try:
            if "name" in payload:
                name = text_field(payload, "name", "", 100)
                if len(name) < 2:
                    return api_error("Nama mahasiswa wajib diisi")
            if "nim" in payload:
                nim = text_field(payload, "nim", "", 20)
                if not NIM_PATTERN.fullmatch(nim):
                    return api_error("NIM harus berupa 6-20 digit angka")
            if "id" in payload:
                new_id = text_field(payload, "id", "", 16).upper()
                if not STUDENT_ID_PATTERN.fullmatch(new_id):
                    return api_error(
                        "Kode subjek 1-16 karakter: huruf, angka, atau tanda hubung"
                    )
            if "note" in payload:
                raw_note = payload.get("note")
                if raw_note is not None and not isinstance(raw_note, str):
                    return api_error("Catatan harus berupa teks")
                note = (raw_note or "").strip()[:100] or None
        except ValueError as error:
            return api_error(str(error))

        try:
            updated = database.update_student(
                student_id, name, nim, note, new_id=new_id
            )
        except INTEGRITY_ERRORS:
            return api_error("ID atau NIM sudah dipakai mahasiswa lain", 409)
        if updated is None:
            return api_error("Data mahasiswa tidak ditemukan", 404)
        if new_id != student_id:
            move_enrollment_dir(config, student_id, new_id)
        gallery.invalidate()
        return jsonify({"student": serialize_student(updated)})

    def analyze_photo(raw):
        """Validasi satu berkas foto dan ekstrak embedding SFace (YuNet+SFace).

        Dipakai endpoint tunggal, validasi per sampel, dan enrollment batch.
        Melempar PhotoValidationError dengan ``kind`` untuk status di UI.
        """
        if pipeline is None:
            raise PhotoValidationError(
                "Pipeline wajah tidak tersedia", kind="pipeline_unavailable", status=503
            )
        if len(raw) > config.MAX_UPLOAD_MB * 1024 * 1024:
            raise PhotoValidationError(
                f"Ukuran berkas maksimal {config.MAX_UPLOAD_MB} MB",
                kind="too_large",
                status=413,
            )
        if not raw.startswith(b"\xff\xd8\xff"):
            raise PhotoValidationError(
                "Berkas harus berupa JPEG yang valid", kind="invalid_file"
            )

        image = cv2.imdecode(np.frombuffer(raw, dtype=np.uint8), cv2.IMREAD_COLOR)
        if image is None:
            raise PhotoValidationError(
                "Gambar tidak dapat dibaca", kind="invalid_file"
            )
        height, width = image.shape[:2]
        if width < 640 or height < 480:
            raise PhotoValidationError(
                f"Resolusi minimal 640 × 480 piksel (berkas ini {width}×{height})",
                kind="too_small",
            )

        faces = pipeline.detect(image)
        if len(faces) == 0:
            raise PhotoValidationError(
                "Wajah tidak terdeteksi pada foto", kind="no_face"
            )
        if len(faces) != 1:
            raise PhotoValidationError(
                "Foto memuat lebih dari satu wajah; enrollment wajib tepat satu wajah",
                kind="multiple_faces",
            )
        quality_ok, reason = pipeline.quality_check(image, faces[0])
        if not quality_ok:
            raise PhotoValidationError(
                QUALITY_MESSAGES.get(reason, "Kualitas foto belum memenuhi syarat"),
                kind="quality",
            )

        embedding = pipeline.embedding(image, faces[0])
        if embedding is None:
            raise PhotoValidationError(
                "Embedding wajah gagal dibuat", kind="invalid_file"
            )

        return {
            "image": image,
            "embedding": embedding,
            "face_score": round(float(faces[0][-1]), 4),
            "width": int(width),
            "height": int(height),
            "size_bytes": len(raw),
            "digest": hashlib.sha256(raw).hexdigest(),
            "faces": 1,
        }

    def validate_photo(student_id, raw):
        """Hasil validasi satu sampel untuk UI; tidak menulis apa pun."""
        result = {
            "valid": True,
            "kind": "valid",
            "message": "Wajah terdeteksi",
            "faceScore": None,
            "faces": 0,
            "width": None,
            "height": None,
            "sizeBytes": len(raw),
        }
        try:
            analyzed = analyze_photo(raw)
        except PhotoValidationError as error:
            result.update(valid=False, kind=error.kind, message=error.message)
            return result
        result.update(
            faceScore=analyzed["face_score"],
            faces=analyzed["faces"],
            width=analyzed["width"],
            height=analyzed["height"],
        )
        if student_id and database.photo_exists(student_id, analyzed["digest"]):
            result.update(
                valid=False,
                kind="duplicate",
                message="Foto duplikat; sudah pernah diunggah untuk mahasiswa ini",
            )
        return result

    def persist_photo(student_id, analyzed):
        """Simpan foto teranalisis + embedding SFace; kembalikan (photo_id, path)."""
        student_dir = config.ENROLLMENT_DIR / student_id
        student_dir.mkdir(parents=True, exist_ok=True)

        stored_name = f"{uuid.uuid4().hex}.jpg"
        stored_path = student_dir / stored_name
        # Simpan ulang JPEG agar metadata EXIF (termasuk lokasi) tidak tersimpan.
        encoded_ok, sanitized = cv2.imencode(
            ".jpg", analyzed["image"], [int(cv2.IMWRITE_JPEG_QUALITY), 92]
        )
        if not encoded_ok:
            raise RequestError("Gambar tidak dapat disimpan")
        stored_path.write_bytes(sanitized.tobytes())

        try:
            photo_id = database.add_enrollment(
                student_id,
                f"{student_id}/{stored_name}",
                analyzed["digest"],
                pipeline.model_name,
                analyzed["embedding"],
            )
        except INTEGRITY_ERRORS:
            stored_path.unlink(missing_ok=True)
            raise RequestError("Foto ini sudah pernah diunggah", 409)
        except Exception:
            stored_path.unlink(missing_ok=True)
            raise
        return photo_id, stored_path

    def store_photo(student_id, upload, replace=False):
        if pipeline is None:
            raise RequestError("Pipeline wajah tidak tersedia", 503)
        if not upload or not upload.filename:
            raise RequestError("Berkas foto wajib diunggah")

        try:
            analyzed = analyze_photo(upload.read())
        except PhotoValidationError as error:
            raise RequestError(error.message, error.status) from error

        if not replace and database.photo_exists(student_id, analyzed["digest"]):
            raise RequestError("Foto ini sudah pernah diunggah", 409)

        if replace:
            for relative in database.delete_student_photos(student_id):
                (config.ENROLLMENT_DIR / relative).unlink(missing_ok=True)
            shutil.rmtree(config.ENROLLMENT_DIR / student_id, ignore_errors=True)

        photo_id, _stored_path = persist_photo(student_id, analyzed)

        gallery.invalidate()
        return (
            serialize_student(database.get_student(student_id)),
            photo_id,
            analyzed["face_score"],
        )

    @app.post("/api/students/<student_id>/enroll")
    def enroll_student(student_id):
        require_student(student_id)
        upload = request.files.get("file")
        filename = upload.filename if upload else ""
        if not filename:
            return api_error("Berkas foto wajib diunggah")
        if "/" in filename or "\\" in filename:
            return api_error("Nama berkas tidak valid")
        match = ENROLLMENT_PATTERN.fullmatch(filename)
        if not match:
            return api_error(
                "Nama berkas harus mengikuti pola S01_ekspresi_netral_1.jpg "
                "atau ID-59_ekspresi_netral_1.jpg"
            )
        if match.group(1).upper() != student_id.upper():
            return api_error("Kode subjek pada nama berkas tidak sesuai mahasiswa")

        student, photo_id, face_score = store_photo(student_id, upload)
        return (
            jsonify(
                {
                    "student": student,
                    "photo": {"id": photo_id, "faceScore": face_score},
                }
            ),
            201,
        )

    @app.post("/api/students/<student_id>/photo")
    def add_student_photo(student_id):
        require_student(student_id)
        student, photo_id, face_score = store_photo(
            student_id, request.files.get("file")
        )
        return (
            jsonify(
                {
                    "student": student,
                    "photo": {"id": photo_id, "faceScore": face_score},
                }
            ),
            201,
        )

    @app.put("/api/students/<student_id>/photo")
    def replace_student_photo(student_id):
        require_student(student_id)
        student, photo_id, face_score = store_photo(
            student_id, request.files.get("file"), replace=True
        )
        return jsonify(
            {
                "student": student,
                "photo": {"id": photo_id, "faceScore": face_score},
            }
        )

    @app.post("/api/students/<student_id>/photos/validate")
    def validate_student_photo(student_id):
        """Validasi satu sampel dengan YuNet tanpa menyimpan (status di UI)."""
        require_student(student_id)
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return jsonify(
                {
                    "valid": False,
                    "kind": "invalid_file",
                    "message": "Berkas foto wajib diunggah",
                    "faceScore": None,
                    "faces": 0,
                    "width": None,
                    "height": None,
                    "sizeBytes": 0,
                }
            ), 400
        result = {"filename": upload.filename, **validate_photo(student_id, upload.read())}
        status = 503 if result["kind"] == "pipeline_unavailable" else 200
        return jsonify(result), status

    @app.post("/api/students/<student_id>/photos/batch")
    def enroll_student_photos_batch(student_id):
        """Proses seluruh sampel foto sekaligus (jumlah dinamis, bukan wajib 10).

        Semua berkas divalidasi/diekstrak embedding-nya lebih dulu; bila ada
        yang gagal (termasuk duplikat di dalam batch atau di database), tidak
        ada foto yang disimpan dan hasil per berkas dikembalikan ke UI.
        """
        require_student(student_id)
        uploads = [u for u in request.files.getlist("files") if u and u.filename]
        if not uploads:
            uploads = [u for u in request.files.getlist("file") if u and u.filename]
        if not uploads:
            return api_error("Tidak ada berkas foto yang diunggah")
        if len(uploads) > MAX_BATCH_PHOTOS:
            return api_error(
                f"Maksimal {MAX_BATCH_PHOTOS} foto per proses enrollment"
            )

        analyzed_items = []
        results = []
        seen_digests = set()
        for index, upload in enumerate(uploads):
            entry = {
                "index": index,
                "filename": upload.filename,
                "valid": True,
                "kind": "valid",
                "message": "Wajah terdeteksi",
                "faceScore": None,
            }
            try:
                analyzed = analyze_photo(upload.read())
            except PhotoValidationError as error:
                entry.update(valid=False, kind=error.kind, message=error.message)
                if error.kind == "pipeline_unavailable":
                    return api_error(error.message, 503)
                results.append(entry)
                analyzed_items.append(None)
                continue
            entry.update(
                faceScore=analyzed["face_score"],
                width=analyzed["width"],
                height=analyzed["height"],
                sizeBytes=analyzed["size_bytes"],
            )
            if analyzed["digest"] in seen_digests:
                entry.update(
                    valid=False,
                    kind="duplicate",
                    message="Foto duplikat di dalam kumpulan sampel ini",
                )
            elif database.photo_exists(student_id, analyzed["digest"]):
                entry.update(
                    valid=False,
                    kind="duplicate",
                    message="Foto duplikat; sudah pernah diunggah untuk mahasiswa ini",
                )
            seen_digests.add(analyzed["digest"])
            results.append(entry)
            analyzed_items.append(analyzed if entry["valid"] else None)

        if any(not entry["valid"] for entry in results):
            return (
                jsonify(
                    {
                        "error": "Ada sampel foto yang belum memenuhi syarat; "
                        "perbaiki lalu simpan kembali. Tidak ada foto yang disimpan.",
                        "results": results,
                    }
                ),
                400,
            )

        saved = []
        try:
            for upload, analyzed in zip(uploads, analyzed_items):
                photo_id, stored_path = persist_photo(student_id, analyzed)
                saved.append((photo_id, stored_path, upload.filename, analyzed))
        except Exception:
            # Batch bersifat atomik: batalkan foto yang sudah tersimpan.
            for photo_id, stored_path, _name, _analyzed in saved:
                relative = database.delete_photo(photo_id)
                if relative:
                    (config.ENROLLMENT_DIR / relative).unlink(missing_ok=True)
                stored_path.unlink(missing_ok=True)
            gallery.invalidate()
            raise

        gallery.invalidate()
        return (
            jsonify(
                {
                    "student": serialize_student(database.get_student(student_id)),
                    "photos": [
                        {
                            "id": saved_photo_id,
                            "filename": name,
                            "faceScore": analyzed["face_score"],
                        }
                        for saved_photo_id, _path, name, analyzed in saved
                    ],
                    "saved": len(saved),
                    "results": results,
                }
            ),
            201,
        )

    @app.post("/api/students/import")
    def import_students():
        upload = request.files.get("file")
        if not upload or not upload.filename:
            return api_error("Berkas Excel wajib diunggah")
        if not upload.filename.lower().endswith((".xlsx", ".xlsm")):
            return api_error("Berkas harus berformat Excel (.xlsx)")

        try:
            from openpyxl import load_workbook
        except ImportError:
            return api_error(
                "openpyxl belum terpasang; jalankan pip install -r requirements.txt",
                503,
            )

        try:
            workbook = load_workbook(
                io.BytesIO(upload.read()), data_only=True, read_only=True
            )
        except Exception:
            return api_error("Berkas Excel tidak dapat dibaca")

        try:
            records = parse_student_sheet(workbook)
        finally:
            workbook.close()
        if not records:
            return api_error("Tidak ada baris mahasiswa pada berkas Excel")

        existing = database.list_students()
        by_nim = {
            row["nim"]: row for row in existing if row["nim"] and row["nim"] != "-"
        }
        by_id = {row["id"]: row for row in existing}

        matched_ids = set()
        plan = []
        for record in records:
            current = by_nim.get(record["nim"]) if record["nim"] != "-" else None
            if current is None:
                current = by_id.get(record["id"])
            if current is not None and current["id"] in matched_ids:
                current = None
            if current is not None:
                matched_ids.add(current["id"])
            plan.append((record, current))

        removed = 0
        for row in existing:
            if row["id"] in matched_ids:
                continue
            database.delete_student(row["id"])
            shutil.rmtree(config.ENROLLMENT_DIR / row["id"], ignore_errors=True)
            removed += 1

        # ID sementara mencegah bentrok saat dua mahasiswa bertukar kode subjek.
        for index, (_, current) in enumerate(plan):
            if current is None or current["id"] == plan[index][0]["id"]:
                continue
            temp_id = f"TMP-{uuid.uuid4().hex[:8]}"
            updated = database.update_student(
                current["id"],
                current["name"],
                current["nim"],
                current["note"],
                new_id=temp_id,
            )
            if updated is not None:
                move_enrollment_dir(config, current["id"], temp_id)
                current["id"] = temp_id

        created = 0
        updated_count = 0
        errors = []
        for record, current in plan:
            try:
                if current is None:
                    database.create_student(
                        record["name"],
                        record["nim"],
                        "Teknik Informatika",
                        None,
                        student_id=record["id"],
                    )
                    created += 1
                else:
                    database.update_student(
                        current["id"],
                        record["name"],
                        record["nim"],
                        current["note"],
                        new_id=record["id"],
                    )
                    if current["id"] != record["id"]:
                        move_enrollment_dir(config, current["id"], record["id"])
                    updated_count += 1
            except INTEGRITY_ERRORS as error:
                errors.append(f"{record['name']}: {error}")

        gallery.invalidate()
        return jsonify(
            {
                "students": [
                    serialize_student(row) for row in database.list_students()
                ],
                "summary": {
                    "created": created,
                    "updated": updated_count,
                    "removed": removed,
                    "total": len(records),
                    "errors": errors,
                    "assigned": [
                        {"name": record["name"], "id": record["id"]}
                        for record in records
                        if record["assigned"]
                    ],
                },
            }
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
