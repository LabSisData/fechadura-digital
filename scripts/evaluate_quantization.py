"""Offline INT8 candidate comparison; never replaces production models."""
import argparse
import hashlib
import json
from pathlib import Path
import statistics
import time

import cv2
import numpy as np
from lockapp.anti_spoof import crop_patch, probabilities, MODEL_FILES as ANTI_FILES
from lockapp.core import MODEL_FILES, normalized, opencv_threads


def file_hash(path):
    digest = hashlib.sha256()
    with open(path,"rb") as file:
        for chunk in iter(lambda: file.read(1024*1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def cosine(a,b):
    a,b = np.ravel(a).astype(np.float64),np.ravel(b).astype(np.float64)
    denom = np.linalg.norm(a)*np.linalg.norm(b)
    if not denom or not np.isfinite(denom):
        raise ValueError("Vetor inválido")
    return float(np.clip(np.dot(a,b)/denom,-1,1))


def liveness_class(values):
    p = probabilities(values)
    index = int(np.argmax(p))
    return "live" if index == 1 and p[1]>=.8 else ("spoof" if index!=1 and p[index]>=.8 else "uncertain")


def images(folder):
    return sorted(p for p in Path(folder).iterdir() if p.suffix.lower() in (".png",".jpg",".jpeg"))


def dataset(paths, detector, recognizer, scale, baseline_net):
    samples = []
    for path in paths:
        frame = cv2.imread(str(path))
        if frame is None:
            continue
        view = cv2.resize(frame,(320,240))
        _, faces = detector.detect(view)
        if faces is None or len(faces)!=1 or min(faces[0][2:4])<80:
            continue
        face = faces[0].copy()
        if scale is None:
            aligned = recognizer.alignCrop(view, face)
            blob = cv2.dnn.blobFromImage(aligned,1.0,(112,112),swapRB=True,crop=False)
            reference = normalized(recognizer.feature(aligned))
        else:
            face[[0,2,4,6,8,10,12]] *= frame.shape[1]/320
            face[[1,3,5,7,9,11,13]] *= frame.shape[0]/240
            try:
                patch = crop_patch(frame,face,scale)
            except ValueError:
                continue
            blob = cv2.dnn.blobFromImage(patch,1.0,(80,80),swapRB=False,crop=False)
            baseline_net.setInput(blob)
            reference = baseline_net.forward().copy()
        samples.append((blob, reference))
    return samples


def evaluate(args):
    import onnx
    import onnxruntime as ort
    from onnxruntime.quantization import (CalibrationDataReader, QuantFormat, QuantType, quantize_static)

    models = args.models.resolve()
    target = args.output.resolve()
    if target.exists() or models == target or models in target.parents:
        raise ValueError("Use um diretório novo fora dos modelos de produção")
    cal_paths, eval_paths = images(args.calibration), images(args.evaluation)
    if set(map(file_hash,cal_paths)) & set(map(file_hash,eval_paths)):
        raise ValueError("Calibração e avaliação devem ser conjuntos separados")
    cv2.setUseOptimized(True)
    cv2.setNumThreads(opencv_threads())
    detector = cv2.FaceDetectorYN.create(str(models/MODEL_FILES[0]),"", (320,240),.9,.3,5)
    scale = None
    if args.model == "sface":
        source = models/MODEL_FILES[1]
        recognizer = cv2.FaceRecognizerSF.create(str(source),"")
        net = None
    else:
        index = 0 if args.model=="anti-v2" else 1
        filename,scale = ANTI_FILES[index]
        source = models/"antispoof"/filename
        recognizer = None
        net = cv2.dnn.readNetFromONNX(str(source))
    cal = dataset(cal_paths,detector,recognizer,scale,net)
    val = dataset(eval_paths,detector,recognizer,scale,net)
    if len(cal)<20 or len(val)<20:
        raise ValueError("Mínimo de 20 imagens válidas distintas por conjunto; não é certificação")
    options = ort.SessionOptions()
    options.intra_op_num_threads = opencv_threads()
    options.inter_op_num_threads = 1
    original = ort.InferenceSession(str(source),options,providers=["CPUExecutionProvider"])
    input_name = original.get_inputs()[0].name
    # Ensure preprocessing agrees with the actual OpenCV production implementation.
    for blob, reference in val[:5]:
        base = original.run(None,{input_name:blob})[0]
        if scale is None:
            if cosine(base,reference)<.999:
                raise ValueError("Pré-processamento SFace não coincide com OpenCV")
        elif np.max(np.abs(probabilities(base)-probabilities(reference)))>.001:
            raise ValueError("Pré-processamento anti-spoof não coincide com OpenCV")
    class Reader(CalibrationDataReader):
        def __init__(self):
            self.rewind()
        def rewind(self):
            self.iterator = iter({input_name:blob} for blob,_ in cal)
        def get_next(self):
            return next(self.iterator,None)
    target.mkdir(mode=0o700,parents=True)
    candidate = target/"candidate.int8.onnx"
    quantize_static(str(source),str(candidate),Reader(),quant_format=QuantFormat.QDQ,
                    activation_type=QuantType.QUInt8, weight_type=QuantType.QInt8,
                    op_types_to_quantize=["Conv","Gemm","MatMul"],per_channel=True)
    graph = onnx.load(str(candidate))
    quant_nodes = sum(n.op_type in ("QuantizeLinear","DequantizeLinear","QLinearConv","MatMulInteger") for n in graph.graph.node)
    if not quant_nodes:
        raise ValueError("O grafo candidato não contém operações quantizadas")
    optimized = ort.InferenceSession(str(candidate),options,providers=["CPUExecutionProvider"])
    # Warm up both runtimes and measure equivalent input tensors.
    for session in (original,optimized):
        for blob,_ in val[:3]:
            session.run(None,{input_name:blob})
    times={"float":[], "int8":[]}
    similarities, drift, agreement = [],[],[]
    for blob,reference in val:
        results=[]
        for name,session in (("float",original),("int8",optimized)):
            t=time.perf_counter()
            results.append(session.run(None,{input_name:blob})[0])
            times[name].append((time.perf_counter()-t)*1000)
        if scale is None:
            similarities.append(cosine(results[1],reference))
        else:
            drift.append(float(np.max(np.abs(probabilities(results[1])-probabilities(reference)))))
            agreement.append(liveness_class(results[1])==liveness_class(reference))
    report={"model":args.model,"calibration_samples":len(cal),"evaluation_samples":len(val),
            "source_sha256":file_hash(source),"candidate_sha256":file_hash(candidate),
            "source_bytes":source.stat().st_size,"candidate_bytes":candidate.stat().st_size,
            "quant_nodes":quant_nodes,"threads":opencv_threads(),
            "median_ms":{k:statistics.median(v) for k,v in times.items()},
            "min_embedding_cosine":min(similarities) if similarities else None,
            "max_probability_drift":max(drift) if drift else None,
            "liveness_agreement":sum(agreement)/len(agreement) if agreement else None,
            "note":"Experimental ORT comparison. No production change; validate FAR/FRR and target ARM64 before considering deployment."}
    (target/"report.json").write_text(json.dumps(report,indent=2))
    print(json.dumps(report,indent=2))


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("model",choices=["sface","anti-v1","anti-v2"])
    parser.add_argument("calibration",type=Path)
    parser.add_argument("evaluation",type=Path)
    parser.add_argument("output",type=Path)
    parser.add_argument("--models",type=Path,default=Path("models"))
    evaluate(parser.parse_args())
