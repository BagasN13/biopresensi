import threading
from pathlib import Path

import cv2
import numpy as np

DETECTION_MODEL = "face_detection_yunet_2023mar.onnx"
RECOGNITION_MODEL = "face_recognition_sface_2021dec.onnx"
# YuNet's score drops on very large inputs (4032px phone photos scored
# 0.72-0.82, below the 0.85 threshold); detect on a downscaled copy.
MAX_DETECTION_SIDE = 1920

MODEL_SHA256 = {
    DETECTION_MODEL: "8f2383e4dd3cfbb4553ea8718107fc0423210dc964f9f4280604804ed2552fa4",
    RECOGNITION_MODEL: "0ba9fbfa01b5270c96627c4ef784da859931e02f04419c829e83484087c34e79",
}


def _sha256(path):
    import hashlib

    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for chunk in iter(lambda: handle.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


class FacePipeline:
    """YuNet detection, quality check, SFace alignment + 128-D embedding."""

    def __init__(
        self,
        models_dir,
        detection_score=0.85,
        min_face_px=64,
        blur_threshold=35.0,
        brightness_min=45.0,
        brightness_max=220.0,
    ):
        models_dir = Path(models_dir)
        detection_path = models_dir / DETECTION_MODEL
        recognition_path = models_dir / RECOGNITION_MODEL
        if not detection_path.exists() or not recognition_path.exists():
            raise FileNotFoundError(
                "Model YuNet/SFace tidak ditemukan di "
                f"{models_dir}. Lihat backend/models/README.md."
            )
        for path, expected in (
            (detection_path, MODEL_SHA256[DETECTION_MODEL]),
            (recognition_path, MODEL_SHA256[RECOGNITION_MODEL]),
        ):
            if _sha256(path) != expected:
                raise ValueError(
                    f"Checksum model tidak cocok: {path.name}. "
                    "Unduh ulang dari OpenCV Zoo."
                )

        self.detector = cv2.FaceDetectorYN.create(
            str(detection_path), "", (320, 320), detection_score, 0.3, 5000
        )
        self.recognizer = cv2.FaceRecognizerSF.create(str(recognition_path), "")
        # Detektor/recognizer OpenCV tidak thread-safe dan dipakai bersama oleh
        # thread kamera (real-time) dan request upload. ``setInputSize`` +
        # ``detect`` harus atomik, bila tidak ukuran input dari panggilan lain
        # bisa menyusup di antaranya dan OpenCV melempar error.
        self._lock = threading.Lock()
        self.model_name = "SFace 128-D cosine"
        self.min_face_px = min_face_px
        self.blur_threshold = blur_threshold
        self.brightness_min = brightness_min
        self.brightness_max = brightness_max

    def detect(self, frame):
        height, width = frame.shape[:2]
        scale = min(1.0, MAX_DETECTION_SIDE / max(width, height))
        if scale < 1.0:
            resized = cv2.resize(
                frame,
                (max(1, round(width * scale)), max(1, round(height * scale))),
            )
        else:
            resized = frame
        with self._lock:
            self.detector.setInputSize((resized.shape[1], resized.shape[0]))
            _, faces = self.detector.detect(resized)
        if faces is None:
            return np.empty((0, 15), dtype=np.float32)
        if scale < 1.0:
            faces = faces.copy()
            faces[:, :14] *= 1.0 / scale
        return faces

    def quality_check(self, frame, face):
        x, y, width, height = (int(value) for value in face[:4])
        frame_height, frame_width = frame.shape[:2]
        x1, y1 = max(0, x), max(0, y)
        x2, y2 = min(frame_width, x + width), min(frame_height, y + height)
        if x2 <= x1 or y2 <= y1:
            return False, "wajah_terlalu_kecil"

        crop = frame[y1:y2, x1:x2]
        if min(crop.shape[:2]) < self.min_face_px:
            return False, "wajah_terlalu_kecil"

        gray = cv2.cvtColor(crop, cv2.COLOR_BGR2GRAY)
        if cv2.Laplacian(gray, cv2.CV_64F).var() < self.blur_threshold:
            return False, "buram"

        brightness = float(gray.mean())
        if brightness < self.brightness_min:
            return False, "terlalu_gelap"
        if brightness > self.brightness_max:
            return False, "terlalu_terang"
        return True, "ok"

    def embedding(self, frame, face):
        with self._lock:
            aligned = self.recognizer.alignCrop(frame, face)
            feature = self.recognizer.feature(aligned).reshape(-1).astype(np.float32)
        norm = float(np.linalg.norm(feature))
        if norm == 0:
            return None
        return feature / norm

    def analyze(self, frame):
        results = []
        for face in self.detect(frame):
            quality_ok, reason = self.quality_check(frame, face)
            x, y, width, height = (int(value) for value in face[:4])
            item = {
                "box": (x, y, width, height),
                "detection_score": float(face[-1]),
                "quality": quality_ok,
                "reason": reason,
                "embedding": None,
            }
            if quality_ok:
                item["embedding"] = self.embedding(frame, face)
            results.append(item)
        return results
