"""Joint (full-set) calibration of the UK total-variation sets (Reviewer 1, point 8).

The submitted analysis calibrates each total-variation radius at the 90%
quantile of calibration-month scores. Because the score is the full-set
distance itself, 90% of calibration cases lie inside their full set by
construction, but only 87.45% of September-December test cases do: the month
shift erodes joint coverage.

This script asks what joint coverage would cost. It repeats the original
split (fit Jan-May, calibrate Jun-Aug, test Sep-Dec) with the calibration
level raised from 90% to 99%, and for each level reports full-set coverage,
positive-flow coverage, median width and threshold resolution at 5, 10, 25
and 50% of the group total. It also reports, descriptively, the smallest
common scaling of both radii that would have given 90% full-set coverage in
the test months. That scaling uses the test outcomes and is not a calibration
rule.

The 90% level is checked against recorded_results/decision before anything
else is reported. Interval logic mirrors decision_analysis.py, and every
interval is checked against the production kernel.
"""
from pathlib import Path
from collections import defaultdict
import argparse, json, math, statistics, sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "code"))
from uk_alternative_partitions import read_movements, RAW_NAME, RAW_SHA256, CHANNELS  # noqa: E402
from production_compositional import compositional_allocation  # noqa: E402

LEVELS = (0.90, 0.925, 0.95, 0.975, 0.99)
THRESHOLDS = (0.05, 0.10, 0.25, 0.50)
FIT, CAL, TEST = range(1, 6), range(6, 9), range(9, 13)
TOL = 1e-8


def quantile(a, level):
    return sorted(a)[min(len(a), math.ceil((len(a) + 1) * level)) - 1]


def setup(ag):
    training = defaultdict(lambda: defaultdict(float))
    for (s, m, c), dests in ag.items():
        if m in FIT:
            for d, v in dests.items():
                training[s, c][d] += v
    anchors = {}
    for s in sorted({x[0] for x in ag}):
        if any(sum(sum(ag[s, m, c].values()) for m in months for c in CHANNELS) <= 0 for months in (FIT, CAL, TEST)):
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
        return names, p, y, N, R

    scores = {c: [] for c in CHANNELS}
    for s in anchors:
        for c in CHANNELS:
            for m in CAL:
                names, p, y, N, R = case(s, m, c)
                if R > 0:
                    scores[c].append(float(sum(abs(y / R - p)) / 2))
    tests = [(c,) + case(s, m, c) for s in anchors for m in TEST for c in CHANNELS]
    return scores, tests


def evaluate(radii, tests, check_kernel=False):
    positive, fullset, compartments = [], [], []
    gap = 0.0
    for c, names, p, y, N, R in tests:
        tv = radii[c]
        lo = np.maximum(0, p - tv) * R; hi = np.minimum(1, p + tv) * R
        if len(names) == 1:
            lo[:] = R; hi[:] = R
        if check_kernel:
            eng = compositional_allocation(remainder_mass=R, destinations=names, historical_shares=p.tolist(), epsilon=tv)
            gap = max(gap, max(abs(a - v.lower_mass) for a, v in zip(lo, eng.coordinates)),
                      max(abs(b - v.upper_mass) for b, v in zip(hi, eng.coordinates)))
        if R > 0:
            fullset.append(bool(sum(abs(y / R - p)) / 2 <= tv + TOL))
        for j in range(len(names)):
            if y[j] > 0:
                positive.append((lo[j], hi[j], float(y[j]), R))
            if N > 0:
                compartments.append((lo[j], hi[j], float(y[j]), N))
    decisions = []
    for f in THRESHOLDS:
        resolved = above = wrong = 0
        for lo, hi, t, N in compartments:
            thr = f * N
            state = 1 if lo >= thr - TOL else (0 if hi < thr - TOL else None)
            if state is not None:
                resolved += 1; above += state; wrong += int(state != int(t >= thr - TOL))
        decisions.append({"threshold": f, "cases": len(compartments), "resolved": resolved,
                          "resolved_fraction": resolved / len(compartments), "above": above, "wrong": wrong})
    return {
        "full_set_cases": len(fullset), "full_set_coverage": statistics.mean(fullset),
        "positive_compartments": len(positive),
        "positive_coverage": sum(l - TOL <= t <= h + TOL for l, h, t, R in positive) / len(positive),
        "median_positive_width_over_remainder": statistics.median((h - l) / R for l, h, t, R in positive),
        "decisions": decisions, "production_kernel_max_gap": gap,
    }


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    scores, tests = setup(read_movements(Path(inputs_dir) / RAW_NAME))
    rows = []
    for level in LEVELS:
        radii = {c: quantile(v, level) for c, v in scores.items()}
        r = evaluate(radii, tests, check_kernel=True)
        assert r["production_kernel_max_gap"] < 1e-8, level
        rows.append({"calibration_level": level, "tv_radius": radii, **r})

    # the 90% level must equal the recorded submission results
    rec = json.loads((Path(recorded_dir) / "RESULTS.json").read_text(encoding="utf-8"))
    base, m = rows[0], rec["metrics"]["temflow_tv"]
    for c in CHANNELS:
        assert math.isclose(base["tv_radius"][c], rec["radii"][c]["tv"], rel_tol=0, abs_tol=1e-15), c
    for k in ("positive_coverage", "full_set_coverage", "median_positive_width_over_remainder"):
        assert math.isclose(base[k], m[k], rel_tol=1e-12, abs_tol=1e-12), k
    recd = {d["threshold"]: d for d in rec["decisions"] if d["method"] == "temflow_tv" and d["selection"] == "all"}
    for d in base["decisions"]:
        r = recd[d["threshold"]]
        assert (d["cases"], d["resolved"], d["above"], d["wrong"]) == (r["cases"], r["resolved"], r["above"], r["wrong"]), d

    # descriptive: smallest common radius scaling reaching 90% full-set coverage in the test months
    base_r = base["tv_radius"]
    needed = []
    for c, names, p, y, N, R in tests:
        if R > 0:
            needed.append((sum(abs(y / R - p)) / 2) / base_r[c])
    needed.sort()
    k = math.ceil(0.90 * len(needed)) - 1
    scale = needed[k] + 1e-12
    oracle_radii = {c: min(1.0, base_r[c] * scale) for c in CHANNELS}
    oracle = evaluate(oracle_radii, tests)
    assert oracle["full_set_coverage"] >= 0.90

    for r in rows + [dict(calibration_level="test-scaled", tv_radius=oracle_radii, **oracle)]:
        lvl = r["calibration_level"]; lvl = f"{lvl:.1%}" if isinstance(lvl, float) else lvl
        print(f"{lvl:>12}: full-set {r['full_set_coverage'] * 100:.2f}%  positive {r['positive_coverage'] * 100:.2f}%  "
              f"median width {r['median_positive_width_over_remainder'] * 100:.2f}%  resolved "
              + "  ".join(f"{d['threshold']:.0%}:{d['resolved_fraction'] * 100:.2f}%/{d['wrong']}" for d in r["decisions"]), flush=True)
    result = {
        "title": "UK total-variation sets: calibration level and joint (full-set) coverage",
        "status": "Retrospective sensitivity analysis; original month split",
        "raw_sha256": RAW_SHA256,
        "method": "Radius = calibration-month quantile of the full-set (total-variation) score at each level; "
                  "intervals and thresholds as in decision_analysis.py",
        "level_90_matches_recorded_decision_results": True,
        "levels": rows,
        "test_scaled_reference": {
            "note": "Smallest common scaling of the 90% radii giving 90% full-set coverage in the test months. "
                    "Uses test outcomes; descriptive only, not a calibration rule.",
            "scale": scale, "tv_radius": oracle_radii, **oracle},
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
