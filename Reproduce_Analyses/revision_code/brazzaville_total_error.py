"""Brazzaville error on the archived total, for the Array revision.

The original analysis treats the archived Dry-season sample total as exact.
Here the true total may lie within +/-delta of it (delta = 0, 5%, 10%), while
the seven retained reports stay exact. For each product, design (individual
markets, paired markets) and loss state (none, each single report), bounds on
each market's share of the archived total are found by linear programming:

    x >= 0,  1 - delta <= sum(x) <= 1 + delta,  surviving reports exact.

Each LP bound is checked against a closed form. Individual design: retained
markets are fixed; each omitted market lies in [0, remaining + delta], or
[max(0, remaining - delta), remaining + delta] when only one is omitted.
Paired design: surviving pairs lie in [0, pair total]; a lost pair is recovered
from the total only to within +/-delta, so its members lie in [0, pair + delta].
With delta = 0 the results reproduce Table 2 and Table 3 exactly.

Designs are imported unchanged from african_reporting.py.
"""
from pathlib import Path
from collections import Counter, defaultdict
import argparse, csv, hashlib, json, statistics, sys

import numpy as np
from scipy.optimize import linprog

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import RAW_NAME, RAW_SHA256, THRESHOLDS, DESIGNS, arrangement, status  # noqa: E402

DELTAS = (0.0, 0.05, 0.10)
IND, PAIRED = DESIGNS


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(inputs):
    raw = Path(inputs) / RAW_NAME
    assert sha256(raw) == RAW_SHA256, "Unexpected Brazzaville source file"
    totals = defaultdict(float)
    markets, products = set(), set()
    with raw.open(encoding="cp1252", newline="") as fh:
        for row in csv.DictReader(fh):
            totals[row["season"], row["type_produit"], row["nom_marche"]] += float(row["volume_kg"])
            markets.add(row["nom_marche"]); products.add(row["type_produit"])
    return totals, sorted(markets), sorted(products)


def closed_form(ref, groups, design, lost, delta):
    n = len(ref)
    lo, hi = np.zeros(n), np.zeros(n)
    if design == IND:
        retained = [g[0] for i, g in enumerate(groups) if i != lost]
        omitted = [j for j in range(n) if j not in retained]
        lo[retained] = hi[retained] = ref[retained]
        rem = float(ref[omitted].sum())
        hi[omitted] = rem + delta
        if len(omitted) == 1:
            lo[omitted] = max(0.0, rem - delta)
    else:
        for i, g in enumerate(groups):
            hi[g] = float(ref[g].sum()) + (delta if i == lost else 0.0)
    return lo, hi


def lp(ref, groups, lost, delta):
    n = len(ref)
    rows, rhs = [], []
    for i, g in enumerate(groups):
        if i == lost:
            continue
        r = np.zeros(n); r[g] = 1.0
        rows.append(r); rhs.append(float(ref[g].sum()))
    A_ub = np.vstack([np.ones(n), -np.ones(n)]); b_ub = np.array([1 + delta, -(1 - delta)])
    lo, hi = np.zeros(n), np.zeros(n)
    for j in range(n):
        c = np.zeros(n); c[j] = 1.0
        a = linprog(c, A_ub=A_ub, b_ub=b_ub, A_eq=np.vstack(rows), b_eq=np.array(rhs), bounds=(0, None), method="highs")
        z = linprog(-c, A_ub=A_ub, b_ub=b_ub, A_eq=np.vstack(rows), b_eq=np.array(rhs), bounds=(0, None), method="highs")
        assert a.success and z.success
        lo[j], hi[j] = a.fun, -z.fun
    return lo, hi


def recorded_robust(recorded_dir):
    out = {}
    with (Path(recorded_dir) / "threshold_summary.csv").open(encoding="utf-8", newline="") as fh:
        for r in csv.DictReader(fh):
            out[r["design"], float(r["threshold_share"])] = (int(r["robust_above"]) + int(r["robust_below"]))
    return out


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    totals, markets, products = load(inputs_dir)
    n = len(markets)
    max_gap = 0.0; lp_solves = 0
    results = {}
    for delta in DELTAS:
        per_design = {}
        for design in DESIGNS:
            worst = []
            robust = Counter()
            for p in products:
                train = np.array([totals["Rainy", p, m] for m in markets])
                dry = np.array([totals["Dry", p, m] for m in markets])
                if train.sum() <= 0 or dry.sum() <= 0:
                    continue
                ref = dry / dry.sum()
                _, groups = arrangement(markets, train, design)
                widths, statuses = [], {t: [] for t in THRESHOLDS}
                for lost in [None] + list(range(7)):
                    lo, hi = lp(ref, groups, lost, delta)
                    clo, chi = closed_form(ref, groups, design, lost, delta)
                    gap = float(max(np.abs(lo - clo).max(), np.abs(hi - chi).max()))
                    assert gap < 1e-8, (delta, design, p, lost, gap)
                    max_gap = max(max_gap, gap); lp_solves += 2 * n
                    widths.append(float(np.mean(hi - lo)))
                    for t in THRESHOLDS:
                        statuses[t].append([status(lo[j], hi[j], t) for j in range(n)])
                worst.append(max(widths[1:]))
                for t in THRESHOLDS:
                    for j in range(n):
                        u = {s[j] for s in statuses[t]}
                        robust[t] += len(u) == 1 and "unresolved" not in u
            per_design[design] = {"worst_single_loss_mean_width_median": statistics.median(worst),
                                  "worst_single_loss_mean_width_range": [min(worst), max(worst)],
                                  "robust_resolved": {f"{int(100 * t)}pct": robust[t] for t in THRESHOLDS}}
        key = f"delta_{int(round(100 * delta))}pct"
        results[key] = per_design
        i, q = per_design[IND], per_design[PAIRED]
        print(f"delta {delta:.0%}: individual {i['worst_single_loss_mean_width_median'] * 100:.2f}%, "
              f"paired {q['worst_single_loss_mean_width_median'] * 100:.2f}%; robust at 5/10/25/50%: "
              f"{'/'.join(str(v) for v in i['robust_resolved'].values())} and "
              f"{'/'.join(str(v) for v in q['robust_resolved'].values())}", flush=True)

    # delta = 0 must reproduce the submitted Table 2 and Table 3.
    rec = json.loads((Path(recorded_dir) / "RESULTS.json").read_text(encoding="utf-8"))
    medians = {r["design"]: r["worst_single_loss_mean_width_share_median"] for r in rec["summary"]}
    robust0 = recorded_robust(recorded_dir)
    for design in DESIGNS:
        got = results["delta_0pct"][design]
        assert abs(got["worst_single_loss_mean_width_median"] - medians[design]) < 1e-12, design
        for t in THRESHOLDS:
            assert got["robust_resolved"][f"{int(100 * t)}pct"] == robust0[design, t], (design, t)

    result = {"title": "Brazzaville reporting comparison with error on the archived total",
              "status": "Retrospective scenario evaluation; not independent field validation",
              "raw_sha256": RAW_SHA256, "deltas": list(DELTAS), "thresholds": list(THRESHOLDS),
              "model": "True total within +/-delta of the archived total (share units); retained reports exact.",
              "delta_0_reproduces_submitted_tables": True,
              "results": results,
              "validation": {"lp_solves": lp_solves, "maximum_lp_closed_form_gap": max_gap}}
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=root / "inputs" / "brazzaville")
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "african_reporting")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs, a.recorded)
