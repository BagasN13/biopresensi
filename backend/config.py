import os
import secrets
from pathlib import Path

from dotenv import load_dotenv

BASE_DIR = Path(__file__).resolve().parent
load_dotenv(BASE_DIR / ".env")


def _env_bool(name, default):
    value = os.getenv(name)
    if value is None:
        return default
    return value.strip().lower() in {"1", "true", "yes", "on"}


class Config:
    DATA_DIR = Path(os.getenv("DATA_DIR", BASE_DIR / "data")).resolve()
    MODELS_DIR = Path(os.getenv("MODELS_DIR", BASE_DIR / "models")).resolve()
    DB_PATH = Path(os.getenv("DB_PATH", DATA_DIR / "biopresensi.sqlite3")).resolve()
    ENROLLMENT_DIR = Path(os.getenv("ENROLLMENT_DIR", DATA_DIR / "enrollments")).resolve()
    EVALUATION_PATH = Path(
        os.getenv("EVALUATION_PATH", DATA_DIR / "evaluation.json")
    ).resolve()
    FRONTEND_DIST = Path(
        os.getenv("FRONTEND_DIST", BASE_DIR.parent / "frontend" / "dist")
    ).resolve()

    # Engine database: "sqlite" (default) atau "mysql" (XAMPP/MariaDB).
    DB_ENGINE = os.getenv("DB_ENGINE", "sqlite").strip().lower()
    DB_HOST = os.getenv("DB_HOST", "127.0.0.1")
    DB_PORT = int(os.getenv("DB_PORT", "3306"))
    DB_NAME = os.getenv("DB_NAME", "biopresensi")
    DB_USER = os.getenv("DB_USER", "root")
    DB_PASSWORD = os.getenv("DB_PASSWORD", "")

    SECRET_KEY = os.getenv("SECRET_KEY") or secrets.token_hex(32)
    MAX_UPLOAD_MB = int(os.getenv("MAX_UPLOAD_MB", "5"))

    CAMERA_ENABLED = _env_bool("CAMERA_ENABLED", True)
    CAMERA_INDEX = int(os.getenv("CAMERA_INDEX", "0"))
    CAMERA_WIDTH = int(os.getenv("CAMERA_WIDTH", "1280"))
    CAMERA_HEIGHT = int(os.getenv("CAMERA_HEIGHT", "720"))
    CAMERA_FPS = int(os.getenv("CAMERA_FPS", "15"))
    RECOGNITION_INTERVAL = float(os.getenv("RECOGNITION_INTERVAL", "0.4"))

    FACE_THRESHOLD = float(os.getenv("FACE_THRESHOLD", "0.62"))
    DETECTION_SCORE = float(os.getenv("DETECTION_SCORE", "0.85"))
    MIN_FACE_PX = int(os.getenv("MIN_FACE_PX", "64"))
    BLUR_THRESHOLD = float(os.getenv("BLUR_THRESHOLD", "35"))
    BRIGHTNESS_MIN = float(os.getenv("BRIGHTNESS_MIN", "45"))
    BRIGHTNESS_MAX = float(os.getenv("BRIGHTNESS_MAX", "220"))

    TIMEZONE_LABEL = os.getenv("TIMEZONE_LABEL", "WIB")
    LECTURER_NAME = os.getenv("LECTURER_NAME", "Dr. Ir. Dosen Pengampu")
    LECTURER_ROLE = os.getenv("LECTURER_ROLE", "Admin Lab E-1")

    @classmethod
    def ensure_dirs(cls):
        cls.DATA_DIR.mkdir(parents=True, exist_ok=True)
        cls.ENROLLMENT_DIR.mkdir(parents=True, exist_ok=True)
        cls.DB_PATH.parent.mkdir(parents=True, exist_ok=True)
