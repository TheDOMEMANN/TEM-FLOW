"""Alternative UK month partitions for the Array revision (Reviewer 1, point 9).

Re-derives the UK total-variation interval analysis of decision_analysis.py
under three fit / calibrate / test month partitions of the 2010 cattle-movement
file, to show the headline figures are not an artefact of one split:

  original       fit Jan-May, calibrate Jun-Aug, test Sep-Dec (as submitted)
  shifted_early  fit Jan-Apr, calibrate May-Aug, test Sep-Dec
  shifted_late   fit Feb-Jun, calibrate Jul-Sep, test Oct-Dec

The original partition is checked against the recorded decision results. The
interval logic mirrors decision_analysis.py, and every test interval is checked
against the unchanged production kernel (production_compositional.py).
"""
from pathlib import Path
from collections import defaultdict
from datetime import datetime
import argparse, calendar, csv, hashlib, json, math, statistics, sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))
from production_compositional import compositional_allocation  # noqa: E402

RAW_NAME = "cattle-movements-to-slaughterhouses-during-2010.csv"
RAW_SHA256 = "23584327dde9a6f6e59efe1281204cdaf5b9f6a3c69aed9233e43c0c7c163875"
CHANNELS = ("direct", "indirect")
PARTITIONS = (
    ("original", range(1, 6), range(6, 9), range(9, 13)),
    ("shifted_early", range(1, 5), range(5, 9), range(9, 13)),
    ("shifted_late", range(2, 7), range(7, 10), range(10, 13)),
)


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def quantile(a):
    return sorted(a)[min(len(a), math.ceil((len(a) + 1) * 0.9)) - 1]


def read_movements(raw):
    assert sha256(raw) == RAW_SHA256, "Unexpected UK source file"
    ag = defaultdict(lambda: defaultdict(float))
    with raw.open(encoding="utf-8-sig", newline="") as fh:
        for row in csv.DictReader(fh):
            s = row["From County"].strip().upper(); d = row["To County"].strip().upper()
            if not s or not d:
                continue
            try:
                date = datetime.strptime(row["Month & Year of Movement"].strip(), "%b-%y")
                counts = [float(row[f"{c} Movements"].replace(",", "").strip()) for c in ("Direct", "Indirect")]
                if date.year != 2010 or any(not math.isfinite(v) or v < 0 for v in counts):
                    continue
            except (ValueError, KeyError):
                continue
            for c, v in zip(CHANNELS, counts):
                ag[s, date.month, c][d] += v
    return ag


def run_split(ag, label, fit, cal, test):
    fit, cal, test = set(fit), set(cal), set(test)
    training = defaultdict(lambda: defaultdict(float))
    for (s, m, c), dests in ag.items():
        if m in fit:
            for d, v in dests.items():
                training[s, c][d] += v

    anchors = {}
    for s in sorted({x[0] for x in ag}):
        if any(sum(sum(ag[s, m, c].values()) for m in months for c in CHANNELS) <= 0 for months in (fit, cal, test)):
            continue
        vals = {d: sum(training[s, c].get(d, 0) for c in CHANNELS)
                for d in set(training[s, "direct"]) | set(training[s, "indirect"]) if d != s}
        vals = {d: v for d, v in vals.items() if v > 0}
        if vals:
            anchors[s] = sorted(vals, key=lambda d: (-vals[d], d))[0]

    fitted = {}
    for s, a in anchors.items():
        for c in CHANNELS:
            vals = {d: v for d, v in training[s, c].items() if d != a and v > 0}
            names = sorted(vals) + ["UNRESOLVED_DESTINATION"]
            t = sum(vals.values())
            fitted[s, c] = (names, np.array([vals.get(d, 0) / t if t else 1.0 for d in names]))

    def case(s, m, c):
        a = anchors[s]; names, p = fitted[s, c]; counts = ag[s, m, c]
        N = sum(counts.values()); R = N - counts.get(a, 0)
        y = np.array([counts.get(d, 0.0) for d in names])
        y[-1] = sum(v for d, v in counts.items() if d != a and d not in names)
        return names, p, y, R

    scores = {c: [] for c in CHANNELS}
    for s in anchors:
        for c in CHANNELS:
            for m in sorted(cal):
                names, p, y, R = case(s, m, c)
                if R > 0:
                    scores[c].append(float(sum(abs(y / R - p)) / 2))
    radii = {c: quantile(v) for c, v in scores.items()}

    positive, fullset = [], []
    engine_max_gap = 0.0
    for s in anchors:
        for m in sorted(test):
            for c in CHANNELS:
                names, p, y, R = case(s, m, c)
                tv = radii[c]
                lo = np.maximum(0, p - tv) * R; hi = np.minimum(1, p + tv) * R
                if len(names) == 1 and R > 0:
                    lo[:] = R; hi[:] = R
                if R > 0:
                    fullset.append(bool(sum(abs(y / R - p)) / 2 <= tv + 1e-8))
                eng = compositional_allocation(remainder_mass=R, destinations=names,
                                               historical_shares=p.tolist(), epsilon=tv)
                engine_max_gap = max(engine_max_gap,
                                     max(abs(a - v.lower_mass) for a, v in zip(lo, eng.coordinates)),
                                     max(abs(b - v.upper_mass) for b, v in zip(hi, eng.coordinates)))
                for j in range(len(names)):
                    if y[j] > 0:
                        positive.append((lo[j], hi[j], float(y[j]), R))

    coverage = sum(l - 1e-8 <= t <= h + 1e-8 for l, h, t, R in positive) / len(positive)
    median_width = statistics.median((h - l) / R for l, h, t, R in positive)
    assert engine_max_gap < 1e-8, (label, engine_max_gap)
    month = lambda ms: [calendar.month_abbr[m] for m in sorted(ms)]
    return {
        "label": label,
        "fit_months": month(fit), "calibration_months": month(cal), "test_months": month(test),
        "tv_radius": radii, "calibration_counts": {c: len(v) for c, v in scores.items()},
        "sources": len(anchors),
        "positive_compartments": len(positive),
        "positive_coverage": coverage,
        "median_positive_width_over_remainder": median_width,
        "full_set_cases": len(fullset),
        "full_set_coverage": statistics.mean(fullset),
        "production_kernel_max_gap": engine_max_gap,
    }


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    ag = read_movements(Path(inputs_dir) / RAW_NAME)
    splits = []
    for p in PARTITIONS:
        r = run_split(ag, *p)
        splits.append(r)
        print(f"{r['label']:>13}: test {'-'.join([r['test_months'][0], r['test_months'][-1]])}  "
              f"positive coverage {r['positive_coverage'] * 100:.2f}%  median width {r['median_positive_width_over_remainder'] * 100:.2f}%  "
              f"full-set {r['full_set_coverage'] * 100:.2f}% ({r['full_set_cases']} cases)", flush=True)
    rec = json.loads((Path(recorded_dir) / "RESULTS.json").read_text(encoding="utf-8"))["metrics"]["temflow_tv"]
    o = splits[0]
    for key in ("positive_compartments", "full_set_cases"):
        assert o[key] == rec[key], key
    for key in ("positive_coverage", "median_positive_width_over_remainder", "full_set_coverage"):
        assert math.isclose(o[key], rec[key], rel_tol=1e-12, abs_tol=1e-12), key
    result = {
        "title": "UK cattle movements 2010: alternative fit / calibration / test month partitions",
        "status": "Retrospective sensitivity analysis",
        "raw_sha256": RAW_SHA256, "method": "Total-variation intervals at the 90% calibration quantile, as in decision_analysis.py",
        "original_matches_recorded_decision_results": True,
        "partitions": splits,
    }
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=root / "inputs")
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "decision")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs, a.recorded)
