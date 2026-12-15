"""Aggregate consented access-attempt observations, without names or biometrics."""
import argparse
import csv
import json
import math
from collections import Counter


def wilson(errors, total):
    if not total:
        return None
    p, z = errors / total, 1.959963984540054
    den = 1 + z*z/total
    center = (p + z*z/(2*total))/den
    half = z*math.sqrt(p*(1-p)/total + z*z/(4*total*total))/den
    return {"errors": errors, "attempts": total, "rate": p,
            "ci95": [max(0., center-half), min(1., center+half)]}


def evaluate(rows):
    counts = Counter()
    seen = set()
    for row in rows:
        ident = row["attempt"].strip()
        kind, result = row["kind"].strip(), row["result"].strip()
        if not ident or ident in seen:
            raise ValueError("Identificador de tentativa vazio ou duplicado")
        if kind not in ("genuine", "impostor", "presentation"):
            raise ValueError("Tipo de tentativa inválido")
        if result not in ("grant", "deny", "error"):
            raise ValueError("Resultado inválido")
        seen.add(ident)
        counts[kind, result] += 1
    def rate(kind, result):
        total = sum(counts[kind, r] for r in ("grant", "deny", "error"))
        errors = sum(counts[kind, r] for r in result)
        return wilson(errors, total)
    return {
        "attempts": len(seen),
        "FAR": rate("impostor", ("grant",)),
        "FRR_including_errors": rate("genuine", ("deny", "error")),
        "presentation_acceptance": rate("presentation", ("grant",)),
        "operational_errors": sum(counts[kind, "error"] for kind in ("genuine", "impostor", "presentation")),
        "note": "Descriptive attempt-level rates. Not a certification or independent validation."
    }


if __name__ == "__main__":
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("csv")
    args = parser.parse_args()
    with open(args.csv, newline="", encoding="utf-8-sig") as file:
        print(json.dumps(evaluate(csv.DictReader(file)), indent=2))
