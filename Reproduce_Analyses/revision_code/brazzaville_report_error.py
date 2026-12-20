"""Brazzaville reporting comparison with error allowances on the reports.

The original analysis treats the seven retained reports as exact. Survey
volumes are converted from expenditure and price, so each report is better
treated as a bounded-error record: its true value lies within +/-e of the
reported value (e = 0, 5%, 10%, relative). The archived sample total stays
exact. For each product, design (individual markets, paired markets) and loss
state (none, each single report), bounds on every market's share are found by
linear programming, the observed-data formulation of Eq. (1):

    x >= 0,  sum(x) = 1,  (1 - e) r_g <= sum_{j in g} x_j <= (1 + e) r_g
    for every surviving report g.

With e > 0 the paired width is no longer fixed by the accounting identity:
it depends on the market shares. Each LP bound is checked against a closed
form (below). With e = 0 the results reproduce Tables 2 and 3 exactly.

Closed forms. Let S be the surviving reports, lo_g = (1 - e) r_g and
hi_g = (1 + e) r_g. A market not covered by S lies in [0, 1 - sum_S lo_g].
A market that forms a surviving report g on its own lies in
[lo_g, min(hi_g, 1 - sum_{S \\ g} lo_h)]; at least one market is always
uncovered, so its lower bound is not raised. A market in a surviving pair g
lies in [0, min(hi_g, 1 - sum_{S \\ g} lo_h)].

Designs are imported unchanged from african_reporting.py.
"""
from pathlib import Path
from collections import Counter
import argparse, csv, json, statistics, sys

import numpy as np
from scipy.optimize import linprog

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import RAW_SHA256, THRESHOLDS, DESIGNS, arrangement, status  # noqa: E402
from brazzaville_total_error import load, recorded_robust  # noqa: E402

ERRORS = (0.0, 0.05, 0.10)
IND, PAIRED = DESIGNS


def closed_form(ref, groups, lost, e):
    n = len(ref)
    surviving = [g for i, g in enumerate(groups) if i != lost]
    lo_sum = sum((1 - e) * float(ref[g].sum()) for g in surviving)
    lo, hi = np.zeros(n), np.full(n, 1.0 - lo_sum)
    for g in surviving:
        r = float(ref[g].sum())
        cap = min((1 + e) * r, 1.0 - (lo_sum - (1 - e) * r))
        hi[g] = cap
        if len(g) == 1:
            lo[g] = (1 - e) * r
    return lo, hi


def lp(ref, groups, lost, e):
    n = len(ref)
    rows, rhs = [], []
    for i, g in enumerate(groups):
        if i == lost:
            continue
        r = np.zeros(n); r[g] = 1.0; v = float(ref[g].sum())
        rows += [r, -r]; rhs += [(1 + e) * v, -(1 - e) * v]
    A_ub, b_ub = np.vstack(rows), np.array(rhs)
    lo, hi = np.zeros(n), np.zeros(n)
    for j in range(n):
        c = np.zeros(n); c[j] = 1.0
        a = linprog(c, A_ub=A_ub, b_ub=b_ub, A_eq=np.ones((1, n)), b_eq=[1.0], bounds=(0, None), method="highs")
        z = linprog(-c, A_ub=A_ub, b_ub=b_ub, A_eq=np.ones((1, n)), b_eq=[1.0], bounds=(0, None), method="highs")
        assert a.success and z.success
        lo[j], hi[j] = a.fun, -z.fun
    return lo, hi


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    totals, markets, products = load(inputs_dir)
    n = len(markets)
    max_gap = 0.0; lp_solves = 0
    results = {}
    for e in ERRORS:
        per_design = {}
        for design in DESIGNS:
            worst, robust = [], Counter()
            for p in products:
                train = np.array([totals["Rainy", p, m] for m in markets])
                dry = np.array([totals["Dry", p, m] for m in markets])
                if train.sum() <= 0 or dry.sum() <= 0:
                    continue
                ref = dry / dry.sum()
                _, groups = arrangement(markets, train, design)
                widths, statuses = [], {t: [] for t in THRESHOLDS}
                for lost in [None] + list(range(7)):
                    lo, hi = lp(ref, groups, lost, e)
                    clo, chi = closed_form(ref, groups, lost, e)
                    gap = float(max(np.abs(lo - clo).max(), np.abs(hi - chi).max()))
                    assert gap < 1e-8, (e, design, p, lost, gap)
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
        results[f"error_{int(round(100 * e))}pct"] = per_design
        i, q = per_design[IND], per_design[PAIRED]
        print(f"report error {e:.0%}: individual {i['worst_single_loss_mean_width_median'] * 100:.2f}%, "
              f"paired {q['worst_single_loss_mean_width_median'] * 100:.2f}% "
              f"(range {q['worst_single_loss_mean_width_range'][0] * 100:.2f}-{q['worst_single_loss_mean_width_range'][1] * 100:.2f}%); "
              f"robust at 5/10/25/50%: {'/'.join(str(v) for v in i['robust_resolved'].values())} and "
              f"{'/'.join(str(v) for v in q['robust_resolved'].values())}", flush=True)

    rec = json.loads((Path(recorded_dir) / "RESULTS.json").read_text(encoding="utf-8"))
    medians = {r["design"]: r["worst_single_loss_mean_width_share_median"] for r in rec["summary"]}
    robust0 = recorded_robust(recorded_dir)
    for design in DESIGNS:
        got = results["error_0pct"][design]
        assert abs(got["worst_single_loss_mean_width_median"] - medians[design]) < 1e-12, design
        for t in THRESHOLDS:
            assert got["robust_resolved"][f"{int(100 * t)}pct"] == robust0[design, t], (design, t)

    result = {"title": "Brazzaville reporting comparison with error allowances on the reports",
              "status": "Retrospective scenario evaluation; not independent field validation",
              "raw_sha256": RAW_SHA256, "relative_report_errors": list(ERRORS), "thresholds": list(THRESHOLDS),
              "model": "Each surviving report within +/-e of its value (relative); archived sample total exact.",
              "error_0_reproduces_submitted_tables": True,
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
