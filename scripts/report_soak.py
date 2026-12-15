"""Summarize anonymous local performance journal without inventing validation."""
import argparse
import json
import math
import statistics
from collections import Counter


def summarize(rows, interval=10):
    rows = list(rows)
    if not rows:
        raise ValueError("Nenhuma amostra registrada")
    stamps = [r["timestamp"] for r in rows]
    if any(not isinstance(x, (int, float)) or not math.isfinite(x) for x in stamps):
        raise ValueError("Timestamp inválido")
    if any(b <= a for a,b in zip(stamps, stamps[1:])):
        raise ValueError("Timestamp não crescente")
    result = {"samples": len(rows), "observed_hours": (stamps[-1]-stamps[0])/3600,
              "gaps_over_2_intervals": sum(b-a>2*interval for a,b in zip(stamps,stamps[1:])),
              "max_gap_seconds": max((b-a for a,b in zip(stamps,stamps[1:])), default=0),
              "camera_states": dict(Counter(r.get("camera_state", "missing") for r in rows)),
              "arduino_states": dict(Counter(r.get("arduino_state", "missing") for r in rows)),
              "metrics": {}}
    for key in ("analysis_fps", "preview_fps", "analysis_ms", "analysis_p95_ms", "cpu_percent",
                "memory_percent", "temperature_c", "capture_age_ms"):
        values = sorted(r[key] for r in rows if isinstance(r.get(key),(int,float))
                        and math.isfinite(r[key]))
        if values:
            result["metrics"][key] = {"n": len(values), "min": values[0],
                "median": round(statistics.median(values),2),
                "p95": values[max(0,math.ceil(.95*len(values))-1)], "max": values[-1]}
        else:
            result["metrics"][key] = None
    result["note"] = "Sampling journal only; not proof of uninterrupted operation or physical safety."
    return result


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("journal")
    parser.add_argument("--interval", type=float, default=10)
    args = parser.parse_args()
    if args.interval <= 0:
        parser.error("Intervalo deve ser positivo")
    with open(args.journal, encoding="utf-8") as file:
        print(json.dumps(summarize((json.loads(line) for line in file if line.strip()), args.interval), indent=2))
