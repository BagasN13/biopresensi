import io
import sys
import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch

import cv2
import numpy as np

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))

from app import create_app  # noqa: E402
from config import Config  # noqa: E402


class ApiTestCase(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)

        class TestConfig(Config):
            pass

        TestConfig.DATA_DIR = root
        TestConfig.DB_ENGINE = "sqlite"
        TestConfig.DB_PATH = root / "test.sqlite3"
        TestConfig.ENROLLMENT_DIR = root / "enrollments"
        TestConfig.EVALUATION_PATH = root / "evaluation.json"
        TestConfig.FRONTEND_DIST = root / "no-dist"
        TestConfig.CAMERA_ENABLED = False

        self.app = create_app(TestConfig)
        self.client = self.app.test_client()
        self.db = self.app.extensions["biopresensi"]["db"]

    def tearDown(self):
        self.tmp.cleanup()

    def test_bootstrap_seeds_class_and_closed_session(self):
        response = self.client.get("/api/app-data")
        self.assertEqual(response.status_code, 200)
        data = response.get_json()
        self.assertEqual(len(data["students"]), 10)
        self.assertFalse(data["session"]["open"])
        self.assertEqual(data["session"]["id"], "SESI-01")

    def test_session_lifecycle(self):
        opened = self.client.post("/api/sessions/SESI-01/open")
        self.assertEqual(opened.status_code, 200)
        self.assertTrue(opened.get_json()["session"]["open"])

        conflict = self.client.post("/api/sessions", json={})
        self.assertEqual(conflict.status_code, 409)

        closed = self.client.post("/api/sessions/SESI-01/close")
        self.assertFalse(closed.get_json()["session"]["open"])

        created = self.client.post("/api/sessions", json={"room": "Ruang E-205"})
        self.assertEqual(created.status_code, 201)
        self.assertEqual(created.get_json()["session"]["room"], "Ruang E-205")

    def test_create_student_validation(self):
        created = self.client.post(
            "/api/students",
            json={"name": "Mahasiswa Baru", "nim": "2108101099"},
        )
        self.assertEqual(created.status_code, 201)
        student = created.get_json()["student"]
        self.assertEqual(student["id"], "S11")
        self.assertEqual(student["photos"], 0)

        duplicate = self.client.post(
            "/api/students",
            json={"name": "Nama Lain", "nim": "2108101099"},
        )
        self.assertEqual(duplicate.status_code, 409)

        invalid = self.client.post(
            "/api/students", json={"name": "X", "nim": "abc"}
        )
        self.assertEqual(invalid.status_code, 400)

        custom = self.client.post(
            "/api/students",
            json={"id": "ID-99", "name": "Kode Manual", "nim": "2108101098"},
        )
        self.assertEqual(custom.status_code, 201, custom.get_json())
        self.assertEqual(custom.get_json()["student"]["id"], "ID-99")

        no_nim = self.client.post(
            "/api/students",
            json={"name": "Tanpa NIM", "nim": "-"},
        )
        self.assertEqual(no_nim.status_code, 201, no_nim.get_json())

    def test_threshold_update_and_validation(self):
        response = self.client.patch(
            "/api/sessions/SESI-01", json={"threshold": 0.7}
        )
        self.assertEqual(response.status_code, 200)
        self.assertAlmostEqual(response.get_json()["session"]["threshold"], 0.7)

        invalid = self.client.patch(
            "/api/sessions/SESI-01", json={"threshold": 0.99}
        )
        self.assertEqual(invalid.status_code, 400)

    def test_manual_attendance_and_csv(self):
        self.client.post("/api/sessions/SESI-01/open")

        added = self.client.post(
            "/api/sessions/SESI-01/attendance",
            json={"student_id": "S01", "status": "Hadir"},
        )
        self.assertEqual(added.status_code, 200)
        rows = added.get_json()["attendance"]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["method"], "Koreksi")

        duplicate = self.client.post(
            "/api/sessions/SESI-01/attendance",
            json={"student_id": "S01", "status": "Hadir"},
        )
        self.assertEqual(len(duplicate.get_json()["attendance"]), 1)

        exported = self.client.get("/api/sessions/SESI-01/export.csv")
        self.assertEqual(exported.status_code, 200)
        text = exported.data.decode("utf-8-sig")
        self.assertIn("Bagasnanta Purnomo", text)
        self.assertIn("Hadir", text)

        removed = self.client.post(
            "/api/sessions/SESI-01/attendance",
            json={"student_id": "S01", "status": "Absen"},
        )
        self.assertEqual(removed.get_json()["attendance"], [])

    def test_patch_attendance(self):
        self.client.post("/api/sessions/SESI-01/open")
        self.client.post(
            "/api/sessions/SESI-01/attendance",
            json={"student_id": "S02", "status": "Hadir"},
        )
        rows = self.client.get("/api/sessions/SESI-01/attendance").get_json()[
            "attendance"
        ]
        attendance_id = rows[0]["id"]

        patched = self.client.patch(
            f"/api/attendance/{attendance_id}", json={"status": "Absen"}
        )
        self.assertEqual(patched.status_code, 200)
        remaining = self.client.get("/api/sessions/SESI-01/attendance").get_json()[
            "attendance"
        ]
        self.assertEqual(remaining, [])

    def test_enrollment_upload_with_pipeline_stub(self):
        image = np.full((480, 640, 3), 180, dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", image)
        self.assertTrue(ok)
        raw = encoded.tobytes()
        face = np.zeros((1, 15), dtype=np.float32)
        face[0, :4] = [100, 100, 200, 200]
        face[0, -1] = 0.99
        vector = np.ones(128, dtype=np.float32) / np.sqrt(128)
        pipeline = self.app.extensions["biopresensi"]["pipeline"]

        with patch.object(pipeline, "detect", return_value=face), patch.object(
            pipeline, "quality_check", return_value=(True, "ok")
        ), patch.object(pipeline, "embedding", return_value=vector):
            response = self.client.post(
                "/api/students/S01/enroll",
                data={"file": (io.BytesIO(raw), "S01_ekspresi_netral_1.jpg")},
                content_type="multipart/form-data",
            )
            self.assertEqual(response.status_code, 201, response.get_json())
            self.assertEqual(response.get_json()["student"]["photos"], 1)

            duplicate = self.client.post(
                "/api/students/S01/enroll",
                data={"file": (io.BytesIO(raw), "S01_ekspresi_netral_1.jpg")},
                content_type="multipart/form-data",
            )
            self.assertEqual(duplicate.status_code, 409)

        stored = list((Path(self.tmp.name) / "enrollments" / "S01").glob("*.jpg"))
        self.assertEqual(len(stored), 1)

    def test_enrollment_rejects_wrong_filename(self):
        image = np.full((480, 640, 3), 180, dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", image)
        response = self.client.post(
            "/api/students/S01/enroll",
            data={"file": (io.BytesIO(encoded.tobytes()), "foto.jpg")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 400)

    def _enroll(self, student_id, filename, shade=180):
        image = np.full((480, 640, 3), shade, dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", image)
        self.assertTrue(ok)
        raw = encoded.tobytes()
        face = np.zeros((1, 15), dtype=np.float32)
        face[0, :4] = [100, 100, 200, 200]
        face[0, -1] = 0.99
        vector = np.ones(128, dtype=np.float32) / np.sqrt(128)
        pipeline = self.app.extensions["biopresensi"]["pipeline"]
        with patch.object(pipeline, "detect", return_value=face), patch.object(
            pipeline, "quality_check", return_value=(True, "ok")
        ), patch.object(pipeline, "embedding", return_value=vector):
            return self.client.post(
                f"/api/students/{student_id}/enroll",
                data={"file": (io.BytesIO(raw), filename)},
                content_type="multipart/form-data",
            )

    def test_patch_student_moves_id_photos_and_attendance(self):
        enrolled = self._enroll("S01", "S01_ekspresi_netral_1.jpg")
        self.assertEqual(enrolled.status_code, 201)

        self.client.post("/api/sessions/SESI-01/open")
        self.client.post(
            "/api/sessions/SESI-01/attendance",
            json={"student_id": "S01", "status": "Hadir"},
        )

        response = self.client.patch(
            "/api/students/S01",
            json={"id": "ID-59", "name": "Nama Baru", "nim": "2111102441041"},
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        student = response.get_json()["student"]
        self.assertEqual(student["id"], "ID-59")
        self.assertEqual(student["name"], "Nama Baru")
        self.assertEqual(student["photos"], 1)

        self.assertEqual(self.client.get("/api/students/S01").status_code, 404)
        moved = Path(self.tmp.name) / "enrollments" / "ID-59"
        self.assertEqual(len(list(moved.glob("*.jpg"))), 1)

        rows = self.client.get("/api/sessions/SESI-01/attendance").get_json()[
            "attendance"
        ]
        self.assertEqual(len(rows), 1)
        self.assertEqual(rows[0]["studentId"], "ID-59")

        conflict = self.client.patch("/api/students/S02", json={"id": "ID-59"})
        self.assertEqual(conflict.status_code, 409)

        duplicate_nim = self.client.patch(
            "/api/students/S02", json={"nim": "2111102441041"}
        )
        self.assertEqual(duplicate_nim.status_code, 409)

        invalid = self.client.patch("/api/students/S02", json={"id": "a b"})
        self.assertEqual(invalid.status_code, 400)

    def test_replace_student_photo(self):
        first = self._enroll("S01", "S01_ekspresi_netral_1.jpg", shade=120)
        self.assertEqual(first.status_code, 201)

        image = np.full((480, 640, 3), 40, dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", image)
        self.assertTrue(ok)
        raw = encoded.tobytes()
        face = np.zeros((1, 15), dtype=np.float32)
        face[0, :4] = [100, 100, 200, 200]
        face[0, -1] = 0.99
        vector = np.ones(128, dtype=np.float32) / np.sqrt(128)
        pipeline = self.app.extensions["biopresensi"]["pipeline"]
        with patch.object(pipeline, "detect", return_value=face), patch.object(
            pipeline, "quality_check", return_value=(True, "ok")
        ), patch.object(pipeline, "embedding", return_value=vector):
            response = self.client.put(
                "/api/students/S01/photo",
                data={"file": (io.BytesIO(raw), "foto-baru.jpg")},
                content_type="multipart/form-data",
            )
        self.assertEqual(response.status_code, 200, response.get_json())
        self.assertEqual(response.get_json()["student"]["photos"], 1)
        stored = list((Path(self.tmp.name) / "enrollments" / "S01").glob("*.jpg"))
        self.assertEqual(len(stored), 1)

    def test_import_students_from_excel_syncs_by_nim(self):
        from openpyxl import Workbook

        enrolled = self._enroll("S01", "S01_ekspresi_netral_1.jpg")
        self.assertEqual(enrolled.status_code, 201)

        workbook = Workbook()
        sheet = workbook.active
        sheet.append(["NO", "NIM", "Nama Mahasiswa", "ID_SESI 1", "Tanda/Keterangan"])
        sheet.append([1, "2108101001", "BAGASNANTA PURNOMO", "ID-1", ""])
        sheet.append([2, "2111102441041", "SAIPUL", "", ""])
        sheet.append([3, "2211102441018", "RIDHO RAHMAESA", "ID-1", ""])
        buffer = io.BytesIO()
        workbook.save(buffer)
        workbook.close()

        response = self.client.post(
            "/api/students/import",
            data={"file": (io.BytesIO(buffer.getvalue()), "kelas.xlsx")},
            content_type="multipart/form-data",
        )
        self.assertEqual(response.status_code, 200, response.get_json())
        data = response.get_json()
        self.assertEqual(data["summary"]["total"], 3)
        self.assertEqual(data["summary"]["updated"], 1)
        self.assertEqual(data["summary"]["created"], 2)
        self.assertEqual(data["summary"]["removed"], 9)
        self.assertEqual(data["summary"]["errors"], [])

        students = {student["id"]: student for student in data["students"]}
        self.assertEqual(set(students), {"ID-1", "ID-2", "ID-3"})
        self.assertEqual(students["ID-1"]["name"], "BAGASNANTA PURNOMO")
        self.assertEqual(students["ID-1"]["photos"], 1)
        self.assertEqual(students["ID-2"]["nim"], "2111102441041")
        assigned = {item["name"]: item["id"] for item in data["summary"]["assigned"]}
        self.assertEqual(assigned["SAIPUL"], "ID-2")
        self.assertEqual(assigned["RIDHO RAHMAESA"], "ID-3")

        moved = Path(self.tmp.name) / "enrollments" / "ID-1"
        self.assertEqual(len(list(moved.glob("*.jpg"))), 1)

        # Impor ulang tidak menggandakan mahasiswa dan mempertahankan foto.
        again = self.client.post(
            "/api/students/import",
            data={"file": (io.BytesIO(buffer.getvalue()), "kelas.xlsx")},
            content_type="multipart/form-data",
        )
        summary = again.get_json()["summary"]
        self.assertEqual(summary["created"], 0)
        self.assertEqual(summary["removed"], 0)
        self.assertEqual(summary["updated"], 3)
        self.assertEqual(len(again.get_json()["students"]), 3)

    def _photo_bytes(self, shade=180):
        image = np.full((480, 640, 3), shade, dtype=np.uint8)
        ok, encoded = cv2.imencode(".jpg", image)
        self.assertTrue(ok)
        return encoded.tobytes()

    def _stub_pipeline(self, faces):
        pipeline = self.app.extensions["biopresensi"]["pipeline"]
        vector = np.ones(128, dtype=np.float32) / np.sqrt(128)
        return patch.object(pipeline, "detect", return_value=faces), patch.object(
            pipeline, "quality_check", return_value=(True, "ok")
        ), patch.object(pipeline, "embedding", return_value=vector)

    def _one_face(self):
        face = np.zeros((1, 15), dtype=np.float32)
        face[0, :4] = [100, 100, 200, 200]
        face[0, -1] = 0.99
        return face

    def test_photo_validate_endpoint_reports_faces_without_saving(self):
        raw = self._photo_bytes()
        detect, quality, embedding = self._stub_pipeline(self._one_face())
        with detect, quality, embedding:
            ok = self.client.post(
                "/api/students/S01/photos/validate",
                data={"file": (io.BytesIO(raw), "sampel.jpg")},
                content_type="multipart/form-data",
            )
        self.assertEqual(ok.status_code, 200)
        body = ok.get_json()
        self.assertTrue(body["valid"])
        self.assertEqual(body["kind"], "valid")
        self.assertEqual(body["faces"], 1)
        self.assertEqual(self.db.get_student("S01")["photos"], 0)

        empty = np.zeros((0, 15), dtype=np.float32)
        detect, quality, embedding = self._stub_pipeline(empty)
        with detect, quality, embedding:
            bad = self.client.post(
                "/api/students/S01/photos/validate",
                data={"file": (io.BytesIO(raw), "sampel.jpg")},
                content_type="multipart/form-data",
            )
        self.assertEqual(bad.status_code, 200)
        self.assertFalse(bad.get_json()["valid"])
        self.assertEqual(bad.get_json()["kind"], "no_face")

    def test_enrollment_batch_saves_all_and_rejects_duplicates(self):
        first, second = self._photo_bytes(180), self._photo_bytes(90)
        detect, quality, embedding = self._stub_pipeline(self._one_face())
        with detect, quality, embedding:
            saved = self.client.post(
                "/api/students/S01/photos/batch",
                data={
                    "files": [
                        (io.BytesIO(first), "satu.jpg"),
                        (io.BytesIO(second), "dua.jpg"),
                    ]
                },
                content_type="multipart/form-data",
            )
        self.assertEqual(saved.status_code, 201, saved.get_json())
        self.assertEqual(saved.get_json()["saved"], 2)
        self.assertEqual(saved.get_json()["student"]["photos"], 2)
        self.assertEqual(len(list((Path(self.tmp.name) / "enrollments" / "S01").glob("*.jpg"))), 2)

        # Duplikat di dalam batch dan terhadap database ditolak; tidak ada yang disimpan.
        detect, quality, embedding = self._stub_pipeline(self._one_face())
        with detect, quality, embedding:
            dup_batch = self.client.post(
                "/api/students/S01/photos/batch",
                data={
                    "files": [
                        (io.BytesIO(self._photo_bytes(40)), "tiga.jpg"),
                        (io.BytesIO(self._photo_bytes(40)), "tiga-lagi.jpg"),
                    ]
                },
                content_type="multipart/form-data",
            )
            dup_db = self.client.post(
                "/api/students/S01/photos/batch",
                data={"files": [(io.BytesIO(first), "satu-ulang.jpg")]},
                content_type="multipart/form-data",
            )
        self.assertEqual(dup_batch.status_code, 400)
        self.assertEqual(dup_batch.get_json()["results"][1]["kind"], "duplicate")
        self.assertEqual(dup_db.status_code, 400)
        self.assertEqual(dup_db.get_json()["results"][0]["kind"], "duplicate")
        self.assertEqual(self.db.get_student("S01")["photos"], 2)

    def test_evaluation_endpoint_without_report(self):
        response = self.client.get("/api/evaluation")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["available"])


if __name__ == "__main__":
    unittest.main()
