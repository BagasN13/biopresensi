import threading

import numpy as np


class Gallery:
    """Cache embedding galeri dan cocokkan 1:N dengan cosine similarity."""

    def __init__(self, database):
        self.database = database
        self._lock = threading.Lock()
        self._student_ids = []
        self._matrix = np.empty((0, 128), dtype=np.float32)
        self._dirty = True

    def invalidate(self):
        with self._lock:
            self._dirty = True

    def _load(self):
        rows = self.database.gallery_rows()
        student_ids = []
        vectors = []
        for student_id, blob in rows:
            vector = np.frombuffer(blob, dtype=np.float32)
            norm = float(np.linalg.norm(vector))
            if vector.size != 128 or norm == 0:
                continue
            student_ids.append(student_id)
            vectors.append(vector / norm)
        self._student_ids = student_ids
        self._matrix = (
            np.stack(vectors).astype(np.float32)
            if vectors
            else np.empty((0, 128), dtype=np.float32)
        )
        self._dirty = False

    def match(self, embedding):
        if embedding is None:
            return None
        with self._lock:
            if self._dirty:
                self._load()
            if self._matrix.shape[0] == 0:
                return None
            scores = self._matrix @ embedding

        best_per_student = {}
        for student_id, score in zip(self._student_ids, scores):
            score = float(score)
            if score > best_per_student.get(student_id, -1.0):
                best_per_student[student_id] = score

        ranked = sorted(best_per_student.items(), key=lambda item: item[1], reverse=True)
        best_id, best_score = ranked[0]
        runner_up = ranked[1][1] if len(ranked) > 1 else None
        return {
            "student_id": best_id,
            "score": best_score,
            "margin": None if runner_up is None else best_score - runner_up,
        }

    @property
    def size(self):
        with self._lock:
            if self._dirty:
                self._load()
            return int(self._matrix.shape[0])
