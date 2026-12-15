"""Measure facial pipeline on consented local images, without an actuator."""
import argparse
import json
from pathlib import Path
import statistics
import time

import cv2

from lockapp.anti_spoof import AntiSpoofEngine
from lockapp.core import MODEL_FILES, normalized, opencv_threads


def measure(models, images, repeats):
    cv2.setUseOptimized(True)
    cv2.setNumThreads(opencv_threads())
    detector = cv2.FaceDetectorYN.create(str(models / MODEL_FILES[0]), "", (320, 240), .9, .3, 5)
    recognizer = cv2.FaceRecognizerSF.create(str(models / MODEL_FILES[1]), "")
    anti = AntiSpoofEngine(model_dir=models / "antispoof")
    samples = {"detection_ms": [], "identity_ms": [], "liveness_ms": [], "total_ms": []}
    states = {}
    valid = 0
    for _ in range(repeats):
        for path in images:
            frame = cv2.imread(str(path))
            if frame is None:
                continue
            start = time.perf_counter()
            view = cv2.resize(frame, (320, 240))
            _, faces = detector.detect(view)
            samples["detection_ms"].append((time.perf_counter()-start)*1000)
            if faces is None or len(faces) != 1 or min(faces[0][2:4]) < 80:
                continue
            face = faces[0]
            t = time.perf_counter()
            normalized(recognizer.feature(recognizer.alignCrop(view, face)))
            samples["identity_ms"].append((time.perf_counter()-t)*1000)
            actual = face.copy()
            actual[[0,2,4,6,8,10,12]] *= frame.shape[1]/320
            actual[[1,3,5,7,9,11,13]] *= frame.shape[0]/240
            t = time.perf_counter()
            prediction = anti.analyze(frame, actual)
            samples["liveness_ms"].append((time.perf_counter()-t)*1000)
            state = prediction["state"]
            states[state] = states.get(state, 0) + 1
            samples["total_ms"].append((time.perf_counter()-start)*1000)
            valid += 1
    summary = {}
    for key, values in samples.items():
        ordered = sorted(values)
        summary[key] = {"n": len(values), "median": round(statistics.median(values), 2),
                        "p95": round(ordered[max(0, (95*len(values)+99)//100-1)], 2)} if values else None
    return {"threads": cv2.getNumThreads(), "images": len(images), "repeats": repeats,
            "valid_samples": valid, "liveness_states": states, "timings": summary,
            "note": "Offline inference; not camera FPS, not FAR/FRR, not door authorization."}


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("images", type=Path)
    parser.add_argument("--models", type=Path, default=Path("models"))
    parser.add_argument("--repeats", type=int, default=3, choices=range(1, 21))
    args = parser.parse_args()
    images = sorted(p for p in args.images.iterdir() if p.suffix.lower() in (".jpg", ".jpeg", ".png"))
    if not images:
        parser.error("Nenhuma imagem local encontrada")
    print(json.dumps(measure(args.models, images, args.repeats), indent=2))
