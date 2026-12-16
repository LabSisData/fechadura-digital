"""Benchmark reprodutível dos modelos, sem câmera, banco ou controlador físico."""
import argparse
import hashlib
import json
from pathlib import Path
import time

import cv2
import numpy as np

from lockapp.anti_spoof import AntiSpoofEngine
from lockapp.core import normalized
from lockapp.performance import summary
from lockapp.inference import FaceInference


def measure(image, models, repeats=20, threads=2, parallel=False):
    cv2.setUseOptimized(True)
    cv2.setNumThreads(threads)
    original = cv2.imread(str(image))
    if original is None:
        raise ValueError('Imagem de referência inválida')
    frame = cv2.resize(original, (640, 480))
    detector = cv2.FaceDetectorYN.create(str(models/'face_detection_yunet_2023mar.onnx'), '', (320,240), .9,.3,5)
    recognizer = cv2.FaceRecognizerSF.create(str(models/'face_recognition_sface_2021dec.onnx'), '')
    anti = AntiSpoofEngine(model_dir=models/'antispoof')
    timings = {k: [] for k in ('detection_ms','identity_ms','liveness_ms','total_ms')}
    vector = faces = prediction = None
    inference = FaceInference(parallel=parallel)
    try:
        for repeat in range(repeats+3):
            start = time.perf_counter()
            view = cv2.resize(frame, (320,240))
            _,faces = detector.detect(view)
            detected = time.perf_counter()
            if faces is None or len(faces)!=1:
                raise ValueError('A referência precisa conter exatamente um rosto detectável')
            face = faces[0]
            actual = face.copy()
            actual[[0,2,4,6,8,10,12]] *= 2
            actual[[1,3,5,7,9,11,13]] *= 2
            with inference.prepare(anti, frame, actual) as pending:
                vector = normalized(recognizer.feature(recognizer.alignCrop(view,face)))
                identified = time.perf_counter()
                prediction = pending.analyze(frame, actual)
            finished = time.perf_counter()
            if repeat >= 3:
                timings['detection_ms'].append((detected-start)*1000)
                timings['identity_ms'].append((identified-detected)*1000)
                timings['liveness_ms'].append((finished-identified)*1000)
                timings['total_ms'].append((finished-start)*1000)
    finally:
        inference.close()
    result = {'opencv': cv2.__version__, 'threads': threads, 'repeats': repeats,
              'parallel_inference': parallel,
              'input_sha256': hashlib.sha256(image.read_bytes()).hexdigest(),
              'model_sha256': {str(p.relative_to(models)):hashlib.sha256(p.read_bytes()).hexdigest()
                               for p in sorted(models.rglob('*.onnx'))},
              'timings': {k:summary(v) for k,v in timings.items()},
              'liveness_state':prediction['state'], 'liveness_scores':prediction.get('scores'),
              'note':'Inferência em imagem fixa; não mede abertura física nem valida FAR/FRR.'}
    return result, vector, faces


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--image', type=Path, required=True)
    parser.add_argument('--models',type=Path,default=Path('models'))
    parser.add_argument('--repeats',type=int,default=20)
    parser.add_argument('--threads',type=int,default=2)
    parser.add_argument('--parallel', action='store_true',
                        help='Sobrepõe SFace e vivacidade; compare total_ms')
    parser.add_argument('--output',type=Path,required=True)
    parser.add_argument('--comparison-data',type=Path)
    args=parser.parse_args()
    result,vector,faces = measure(args.image,args.models,args.repeats,args.threads,args.parallel)
    args.output.write_text(json.dumps(result,indent=2)+'\n')
    if args.comparison_data:
        np.savez(args.comparison_data, vector=vector, faces=faces)
    print(json.dumps(result,indent=2))
