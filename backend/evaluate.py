"""Evaluasi Rank-1/CMC/FAR/FRR/EER dari dataset sesuai protokol PRD bagian 9.

Struktur nama berkas: S01_<kondisi>_<variasi>_<1|2>.jpg
Galeri memakai pengulangan 1, probe memakai pengulangan 2.
"""

import argparse
import json
import re
import sys
from collections import defaultdict
from datetime import datetime
from pathlib import Path

import cv2
import numpy as np

from config import Config
from face_pipeline import FacePipeline

FILE_PATTERN = re.compile(
    r"^([A-Za-z0-9-]{1,16})_([a-z]+)_([a-z]+)_([12])\.jpg$"
)


def normalize(vector):
    vector = np.asarray(vector, dtype=np.float32).reshape(-1)
    norm = float(np.linalg.norm(vector))
    return vector / norm if norm else None


def lbp_histogram(gray):
    image = gray.astype(np.int16)
    center = image[1:-1, 1:-1]
    code = np.zeros_like(center, dtype=np.uint32)
    offsets = [
        (-1, -1),
        (-1, 0),
        (-1, 1),
        (0, 1),
        (1, 1),
        (1, 0),
        (1, -1),
        (0, -1),
    ]
    for bit, (dy, dx) in enumerate(offsets):
        neighbor = image[1 + dy : image.shape[0] - 1 + dy, 1 + dx : image.shape[1] - 1 + dx]
        code |= ((neighbor >= center).astype(np.uint32) << bit)
    histogram = np.bincount(code.ravel(), minlength=256).astype(np.float32)
    if histogram.sum() == 0:
        return None
    return histogram / histogram.sum()


def collect_records(dataset_dir):
    records = []
    invalid = []
    for path in sorted(dataset_dir.rglob("*")):
        if path.suffix.lower() not in {".jpg", ".jpeg"}:
            continue
        match = FILE_PATTERN.fullmatch(path.name)
        if not match:
            invalid.append(path.name)
            continue
        student, condition, variation, repetition = match.groups()
        records.append(
            {
                "path": path,
                "student": student,
                "condition": condition,
                "variation": variation,
                "repetition": int(repetition),
            }
        )
    if invalid:
        raise ValueError(
            "Nama berkas tidak sesuai protokol: " + ", ".join(sorted(invalid)[:10])
        )
    return records


def extract_features(pipeline, path):
    image = cv2.imread(str(path))
    if image is None:
        return None, "gambar_tidak_terbaca"

    faces = pipeline.detect(image)
    if len(faces) == 0:
        return None, "wajah_tidak_terdeteksi"
    face = max(faces, key=lambda item: float(item[2] * item[3]))
    quality_ok, reason = pipeline.quality_check(image, face)
    if not quality_ok:
        return None, reason

    aligned = pipeline.recognizer.alignCrop(image, face)
    aligned = cv2.resize(aligned, (112, 112))
    gray = cv2.cvtColor(aligned, cv2.COLOR_BGR2GRAY)

    embedding = normalize(pipeline.embedding(image, face))
    if embedding is None:
        return None, "embedding_gagal"

    hog = cv2.HOGDescriptor(
        _winSize=(112, 112),
        _blockSize=(16, 16),
        _blockStride=(8, 8),
        _cellSize=(8, 8),
        _nbins=9,
    )
    hog_vector = normalize(hog.compute(gray))
    lbp_vector = normalize(lbp_histogram(gray))
    return {"embedding": embedding, "hog": hog_vector, "lbp": lbp_vector}, "ok"


def load_gallery(pipeline, records):
    features = {"embedding": defaultdict(list), "hog": defaultdict(list), "lbp": defaultdict(list)}
    kept = []
    skipped = []
    for record in records:
        vectors, reason = extract_features(pipeline, record["path"])
        if vectors is None:
            skipped.append((record["path"].name, reason))
            continue
        for name, vector in vectors.items():
            if vector is not None:
                features[name][record["student"]].append(vector)
        kept.append(record)
    return features, kept, skipped


def load_probes(pipeline, records):
    kept = []
    skipped = []
    for record in records:
        vectors, reason = extract_features(pipeline, record["path"])
        if vectors is None:
            skipped.append((record["path"].name, reason))
            continue
        kept.append((record, vectors))
    return kept, skipped


def rank_probe(gallery, probe):
    scores = {}
    for student_id, vectors in gallery.items():
        if vectors:
            scores[student_id] = max(float(probe @ vector) for vector in vectors)
    if not scores:
        return [], -1.0
    ranked = sorted(scores, key=scores.get, reverse=True)
    return ranked, scores[ranked[0]]


def compute_metrics(gallery_features, probes, threshold):
    known_rankings = []
    known_scores = []
    unknown_scores = []
    for record, probe in probes:
        ranked, best = rank_probe(gallery_features, probe)
        if record["unknown"]:
            unknown_scores.append(best)
        else:
            known_rankings.append((record, ranked, best))
            known_scores.append(best)

    rank1 = (
        sum(
            1
            for record, ranked, _ in known_rankings
            if ranked and ranked[0] == record["student"]
        )
        / len(known_rankings)
        if known_rankings
        else None
    )
    max_rank = len(gallery_features)
    cmc = []
    for rank in range(1, max_rank + 1):
        hit = sum(
            1
            for record, ranked, _ in known_rankings
            if record["student"] in ranked[:rank]
        )
        cmc.append(hit / len(known_rankings) if known_rankings else None)

    far = (
        sum(1 for score in unknown_scores if score >= threshold) / len(unknown_scores)
        if unknown_scores
        else None
    )
    frr = (
        sum(1 for score in known_scores if score < threshold) / len(known_scores)
        if known_scores
        else None
    )
    eer, eer_threshold = compute_eer(known_scores, unknown_scores)

    misidentification = (
        sum(
            1
            for record, ranked, _ in known_rankings
            if ranked and ranked[0] != record["student"] and ranked[0] is not None
        )
        / len(known_rankings)
        if known_rankings
        else None
    )

    return {
        "rank1": rank1,
        "cmc": cmc,
        "far": far,
        "frr": frr,
        "eer": eer,
        "eerThreshold": eer_threshold,
        "misidentification": misidentification,
        "known": len(known_rankings),
        "unknown": len(unknown_scores),
        "_rankings": known_rankings,
        "_scores": known_scores,
    }


def compute_eer(known_scores, unknown_scores):
    if not known_scores or not unknown_scores:
        return None, None
    best = None
    for threshold in np.arange(0.30, 0.951, 0.001):
        far = float(np.mean(np.asarray(unknown_scores) >= threshold))
        frr = float(np.mean(np.asarray(known_scores) < threshold))
        diff = abs(far - frr)
        if best is None or diff < best[0]:
            best = (diff, (far + frr) / 2, float(threshold))
    return round(best[1], 4), round(best[2], 3)


def per_condition(rankings, threshold):
    groups = defaultdict(list)
    for record, ranked, score in rankings:
        groups[record["condition"]].append((record, ranked, score))

    rows = []
    for condition, items in sorted(groups.items()):
        rank1 = sum(
            1
            for record, ranked, _ in items
            if ranked and ranked[0] == record["student"]
        ) / len(items)
        frr = sum(1 for _, _, score in items if score < threshold) / len(items)
        rows.append(
            {
                "condition": condition,
                "rank1": round(rank1, 4),
                "frr": round(frr, 4),
                "probes": len(items),
            }
        )
    return rows


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Evaluasi pipeline wajah sesuai protokol PRD bagian 9."
    )
    parser.add_argument("--dataset", required=True, help="Folder berisi foto .jpg")
    parser.add_argument(
        "--unknown",
        default="",
        help="Kode subjek unknown dipisah koma, mis. S09,S10 (default: 2 subjek terakhir)",
    )
    parser.add_argument(
        "--threshold",
        type=float,
        default=Config.FACE_THRESHOLD,
        help="Threshold cosine untuk FAR/FRR (default: %(default)s)",
    )
    parser.add_argument(
        "--output",
        default=str(Config.EVALUATION_PATH),
        help="Path laporan JSON",
    )
    args = parser.parse_args(argv)

    dataset_dir = Path(args.dataset)
    if not dataset_dir.is_dir():
        parser.error(f"Dataset tidak ditemukan: {dataset_dir}")

    try:
        records = collect_records(dataset_dir)
    except ValueError as error:
        parser.error(str(error))

    gallery_records = [record for record in records if record["repetition"] == 1]
    probe_records = [record for record in records if record["repetition"] == 2]
    subjects = sorted({record["student"] for record in records})

    if args.unknown:
        unknown_subjects = {
            value.strip().upper() for value in args.unknown.split(",") if value.strip()
        }
    else:
        unknown_subjects = set(subjects[-2:]) if len(subjects) > 2 else set()

    classes = sorted(
        {record["student"] for record in gallery_records} - unknown_subjects
    )
    if not classes:
        parser.error("Galeri kosong setelah subjek unknown dikeluarkan")

    pipeline = FacePipeline(
        Config.MODELS_DIR,
        detection_score=Config.DETECTION_SCORE,
        min_face_px=Config.MIN_FACE_PX,
        blur_threshold=Config.BLUR_THRESHOLD,
        brightness_min=Config.BRIGHTNESS_MIN,
        brightness_max=Config.BRIGHTNESS_MAX,
    )

    gallery_features, kept_gallery, skipped_gallery = load_gallery(
        pipeline,
        [record for record in gallery_records if record["student"] not in unknown_subjects],
    )
    probe_for_eval = [
        {**record, "unknown": record["student"] in unknown_subjects}
        for record in probe_records
    ]
    kept_probe, skipped_probe = load_probes(pipeline, probe_for_eval)

    results = {}
    for method, label in [
        ("embedding", "SFace embedding + cosine"),
        ("hog", "HOG + cosine"),
        ("lbp", "LBP + cosine"),
    ]:
        probes = [
            (record, vectors[method])
            for record, vectors in kept_probe
            if vectors[method] is not None
        ]
        results[method] = compute_metrics(
            gallery_features[method], probes, args.threshold
        )
        results[method]["label"] = label

    primary = results["embedding"]
    cmc = [round(value, 4) for value in primary["cmc"] if value is not None]

    report = {
        "generatedAt": datetime.now().astimezone().isoformat(timespec="seconds"),
        "dataset": {
            "records": len(records),
            "subjects": len(subjects),
            "unknownSubjects": sorted(unknown_subjects),
            "gallery": len(kept_gallery),
            "probes": len(kept_probe),
            "skipped": len(skipped_gallery) + len(skipped_probe),
        },
        "threshold": round(args.threshold, 3),
        "rank1": primary["rank1"],
        "cmc": cmc,
        "far": primary["far"],
        "frr": primary["frr"],
        "eer": primary["eer"],
        "eerThreshold": primary["eerThreshold"],
        "misidentification": primary["misidentification"],
        "perCondition": per_condition(primary["_rankings"], args.threshold),
        "ablation": [
            {
                "method": results[key]["label"],
                "rank1": results[key]["rank1"],
                "eer": results[key]["eer"],
            }
            for key in ["embedding", "hog", "lbp"]
        ],
        "skippedFiles": [name for name, _ in skipped_gallery + skipped_probe],
    }

    output_path = Path(args.output)
    output_path.parent.mkdir(parents=True, exist_ok=True)
    output_path.write_text(json.dumps(report, indent=2, ensure_ascii=False), encoding="utf-8")

    print(f"Laporan evaluasi: {output_path}")
    print(f"Rank-1: {report['rank1']}")
    print(f"FAR: {report['far']}  FRR: {report['frr']}  EER: {report['eer']}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
