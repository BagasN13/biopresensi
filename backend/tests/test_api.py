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

    def test_evaluation_endpoint_without_report(self):
        response = self.client.get("/api/evaluation")
        self.assertEqual(response.status_code, 200)
        self.assertFalse(response.get_json()["available"])


if __name__ == "__main__":
    unittest.main()
