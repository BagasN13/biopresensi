import logging
import os
import threading
import time

import cv2
import numpy as np

LOGGER = logging.getLogger(__name__)

GREEN = (120, 200, 90)
RED = (60, 60, 220)
GRAY = (150, 150, 150)

_DEVICE_NAMES_LOCK = threading.Lock()
_DEVICE_NAMES_CACHE = None

VIRTUAL_CAMERA_TOKENS = (
    "virtual",
    "tran",
    "obs",
    "snap camera",
    "manycam",
    "xsplit",
    "epoccam",
    "iriun",
    "camo",
)


def list_device_names(force=False):
    """Nama perangkat kamera sesuai urutan DirectShow (sama dengan index OpenCV).

    OpenCV sendiri tidak menyediakan nama. Di Windows, DirectShow dienumerasi
    lewat pygrabber; daftar di-cache karena urutannya stabil. Bila pygrabber
    tidak tersedia (mis. bukan Windows), kembalikan daftar kosong agar UI
    memakai label cadangan.
    """
    global _DEVICE_NAMES_CACHE
    with _DEVICE_NAMES_LOCK:
        if _DEVICE_NAMES_CACHE is not None and not force:
            return list(_DEVICE_NAMES_CACHE)
        previous = _DEVICE_NAMES_CACHE
        names = []
        if os.name == "nt":
            try:
                import comtypes
                from pygrabber.dshow_graph import FilterGraph

                comtypes.CoInitialize()
                try:
                    names = list(FilterGraph().get_input_devices())
                finally:
                    comtypes.CoUninitialize()
            except Exception:
                LOGGER.warning("Nama perangkat kamera tidak tersedia", exc_info=True)
                # Jangan hapus nama yang sudah pernah berhasil dibaca.
                names = previous or []
        _DEVICE_NAMES_CACHE = names
        return list(names)


def device_source(name):
    """Klasifikasi kasar untuk memberi keterangan sumber kamera."""
    lowered = (name or "").lower()
    if not lowered:
        return None
    if "droid" in lowered:
        return "droidcam"
    if any(token in lowered for token in VIRTUAL_CAMERA_TOKENS):
        return "virtual"
    return "webcam"


def device_label(index, names=None):
    """Label manusiawi untuk index kamera, dengan cadangan "Kamera N"."""
    names = list_device_names() if names is None else names
    if 0 <= index < len(names) and names[index]:
        return names[index]
    return f"Kamera {index + 1}"


class CameraWorker:
    """Thread pembaca kamera; hanya frame terbaru yang disimpan."""

    def __init__(
        self,
        index,
        width,
        height,
        stream_fps,
        recognition_interval,
        pipeline,
        gallery,
        threshold_provider,
        on_recognized,
        name_provider=None,
    ):
        self.index = index
        self.width = width
        self.height = height
        self.stream_fps = max(1, stream_fps)
        self.recognition_interval = max(0.1, recognition_interval)
        self.pipeline = pipeline
        self.gallery = gallery
        self.threshold_provider = threshold_provider
        self.on_recognized = on_recognized
        self.name_provider = name_provider

        self._thread = None
        self._stop_event = threading.Event()
        self._lock = threading.Lock()
        self._jpeg = None
        self._placeholder_cache = None
        self._status = {
            "running": False,
            "connected": False,
            "index": index,
            "width": None,
            "height": None,
            "faces": 0,
            "recognized": 0,
            "last_error": None,
        }

    def start(self):
        if self._thread and self._thread.is_alive():
            return
        self._stop_event.clear()
        self._thread = threading.Thread(target=self._run, name="camera", daemon=True)
        self._thread.start()

    def stop(self):
        self._stop_event.set()
        thread = self._thread
        if thread and thread.is_alive():
            thread.join(timeout=3)
        self._thread = None
        with self._lock:
            self._status["running"] = False
            self._status["connected"] = False
            self._jpeg = None
            self._status["faces"] = 0
            self._status["recognized"] = 0

    def set_index(self, index):
        """Ganti index kamera; mulai ulang thread bila sebelumnya berjalan."""
        if index == self.index:
            return
        was_running = bool(self._thread and self._thread.is_alive())
        self.stop()
        self.index = index
        with self._lock:
            self._status["index"] = index
            self._status["width"] = None
            self._status["height"] = None
            self._status["last_error"] = None
        if was_running:
            self.start()

    def status(self):
        with self._lock:
            status = dict(self._status)
        status["gallery"] = self.gallery.size if self.gallery else 0
        status["pipeline"] = self.pipeline.model_name if self.pipeline else None
        name = (
            self.name_provider(self.index)
            if self.name_provider is not None
            else None
        )
        status["name"] = name
        status["source"] = device_source(name)
        status["label"] = name or f"Kamera {self.index + 1}"
        return status

    def frame(self):
        with self._lock:
            if self._status["connected"] and self._jpeg is not None:
                return self._jpeg
            placeholder = self._placeholder_cache
        if placeholder is None:
            placeholder = self._placeholder()
            with self._lock:
                self._placeholder_cache = placeholder
        return placeholder

    def mjpeg(self):
        while True:
            jpeg = self.frame()
            if jpeg:
                yield (
                    b"--frame\r\nContent-Type: image/jpeg\r\nContent-Length: "
                    + str(len(jpeg)).encode("ascii")
                    + b"\r\n\r\n"
                    + jpeg
                    + b"\r\n"
                )
            time.sleep(1 / self.stream_fps)

    # Internal ---------------------------------------------------------

    def _run(self):
        with self._lock:
            self._status["running"] = True
        self._set_error(None)
        try:
            while not self._stop_event.is_set():
                capture = self._open_capture()
                if capture is None:
                    with self._lock:
                        self._status["connected"] = False
                    self._set_error("Kamera tidak dapat dibuka")
                    self._stop_event.wait(2)
                    continue

                with self._lock:
                    self._status["connected"] = True
                    self._status["width"] = int(capture.get(cv2.CAP_PROP_FRAME_WIDTH))
                    self._status["height"] = int(capture.get(cv2.CAP_PROP_FRAME_HEIGHT))
                self._set_error(None)

                last_recognition = 0.0
                last_encode = 0.0
                last_results = []

                while not self._stop_event.is_set():
                    ok, frame = capture.read()
                    if not ok:
                        self._set_error("Frame kamera terputus")
                        break

                    now = time.monotonic()
                    if self.pipeline and now - last_recognition >= self.recognition_interval:
                        try:
                            last_results = self._recognize(frame)
                        except Exception:
                            LOGGER.exception("Pengenalan wajah gagal pada frame ini")
                            last_results = []
                            self._set_error("Pengenalan wajah gagal")
                        last_recognition = now

                    if now - last_encode >= 1 / self.stream_fps:
                        annotated = self._draw(frame, last_results)
                        self._store_frame(annotated)
                        last_encode = now

                capture.release()
                with self._lock:
                    self._status["connected"] = False
                if not self._stop_event.is_set():
                    self._stop_event.wait(1)
        finally:
            with self._lock:
                self._status["running"] = False
                self._status["connected"] = False

    def _open_capture(self):
        capture = None
        if os.name == "nt":
            capture = cv2.VideoCapture(self.index, cv2.CAP_DSHOW)
            if not capture.isOpened():
                capture.release()
                capture = None
        if capture is None:
            capture = cv2.VideoCapture(self.index)
        if not capture.isOpened():
            capture.release()
            return None
        capture.set(cv2.CAP_PROP_FRAME_WIDTH, self.width)
        capture.set(cv2.CAP_PROP_FRAME_HEIGHT, self.height)
        capture.set(cv2.CAP_PROP_FPS, self.stream_fps)
        return capture

    def _recognize(self, frame):
        threshold = self.threshold_provider()
        results = []
        recognized = 0
        for item in self.pipeline.analyze(frame):
            item = dict(item)
            item["known"] = False
            item["label"] = None
            item["student_id"] = None
            item["score"] = None

            if item["quality"] and item["embedding"] is not None:
                match = self.gallery.match(item["embedding"]) if self.gallery else None
                if match and match["score"] >= threshold:
                    name = self.on_recognized(match["student_id"], match["score"])
                    if name:
                        item["known"] = True
                        item["label"] = name
                        item["student_id"] = match["student_id"]
                        item["score"] = match["score"]
                        recognized += 1
                else:
                    item["label"] = "UNKNOWN"
            elif not item["quality"]:
                item["label"] = "Kualitas rendah"
            results.append(item)

        with self._lock:
            self._status["faces"] = len(results)
            self._status["recognized"] = recognized
        return results

    def _draw(self, frame, results):
        canvas = frame.copy()
        for item in results:
            x, y, width, height = item["box"]
            if item["known"]:
                color = GREEN
                text = f'{item["label"]}  {item["score"]:.3f}'
            elif item["quality"]:
                color = RED
                text = item.get("label") or "UNKNOWN"
            else:
                color = GRAY
                text = item.get("label") or "Kualitas rendah"

            cv2.rectangle(canvas, (x, y), (x + width, y + height), color, 2)
            label_y = max(18, y - 8)
            cv2.putText(
                canvas,
                text,
                (x, label_y),
                cv2.FONT_HERSHEY_SIMPLEX,
                0.55,
                color,
                1,
                cv2.LINE_AA,
            )
        return canvas

    def _store_frame(self, frame):
        ok, buffer = cv2.imencode(".jpg", frame, [int(cv2.IMWRITE_JPEG_QUALITY), 80])
        if not ok:
            return
        with self._lock:
            self._jpeg = buffer.tobytes()

    def _placeholder(self):
        canvas = np.zeros((self.height, self.width, 3), dtype=np.uint8)
        canvas[:] = (20, 24, 26)
        text = "Kamera tidak aktif"
        size = cv2.getTextSize(text, cv2.FONT_HERSHEY_SIMPLEX, 0.9, 2)[0]
        origin = (
            (self.width - size[0]) // 2,
            (self.height + size[1]) // 2,
        )
        cv2.putText(
            canvas,
            text,
            origin,
            cv2.FONT_HERSHEY_SIMPLEX,
            0.9,
            (210, 215, 218),
            2,
            cv2.LINE_AA,
        )
        ok, buffer = cv2.imencode(".jpg", canvas, [int(cv2.IMWRITE_JPEG_QUALITY), 75])
        return buffer.tobytes() if ok else None

    def _set_error(self, message):
        with self._lock:
            self._status["last_error"] = message


class CameraCatalog:
    """Deteksi index kamera yang benar-benar bisa dibuka, di background thread.

    Nama perangkat diambil dari DirectShow (pygrabber) bila tersedia; OpenCV
    hanya memberi index. Label cadangan "Kamera N" dipakai jika nama tidak ada.
    """

    def __init__(self, max_index, status_provider, ttl=20.0):
        self.max_index = max(1, max_index)
        self.status_provider = status_provider
        self.ttl = ttl
        self._lock = threading.Lock()
        self._cameras = []
        self._probing = False
        self._last = 0.0

    def snapshot(self):
        with self._lock:
            stale = (time.monotonic() - self._last) > self.ttl
            should_probe = stale and not self._probing
            if should_probe:
                self._probing = True
            cameras = [dict(camera) for camera in self._cameras]
        if should_probe:
            threading.Thread(
                target=self._probe, name="camera-catalog", daemon=True
            ).start()
        return {"cameras": cameras, "probing": self._probing}

    def invalidate(self):
        with self._lock:
            self._last = 0.0

    def _probe(self):
        results = []
        active = self.status_provider() if self.status_provider else {}
        active_index = active.get("index")
        names = list_device_names(force=True)
        if active.get("connected") and active_index is not None:
            results.append(
                {
                    "index": active_index,
                    "width": active.get("width"),
                    "height": active.get("height"),
                }
            )

        for index in range(self.max_index):
            if index == active_index and active.get("connected"):
                continue
            camera = self._probe_index(index)
            if camera is not None:
                results.append(camera)

        results.sort(key=lambda item: item["index"])
        for item in results:
            name = (
                names[item["index"]]
                if 0 <= item["index"] < len(names) and names[item["index"]]
                else None
            )
            item["name"] = name
            item["source"] = device_source(name)
            item["label"] = name or f"Kamera {item['index'] + 1}"
        with self._lock:
            self._cameras = results
            self._probing = False
            self._last = time.monotonic()

    @staticmethod
    def _probe_index(index):
        capture = None
        try:
            if os.name == "nt":
                capture = cv2.VideoCapture(index, cv2.CAP_DSHOW)
            if capture is None or not capture.isOpened():
                if capture is not None:
                    capture.release()
                capture = cv2.VideoCapture(index)
            if not capture.isOpened():
                return None
            ok, frame = capture.read()
            if not ok or frame is None:
                return None
            return {
                "index": index,
                "width": int(frame.shape[1]),
                "height": int(frame.shape[0]),
            }
        except Exception:
            LOGGER.exception("Gagal memeriksa kamera index %s", index)
            return None
        finally:
            if capture is not None:
                capture.release()
