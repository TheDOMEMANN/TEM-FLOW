"""Threshold conclusions as weighted votes over reports (Brazzaville designs).

Proposition (Supplementary Methods). One level of disjoint reports, exact total, each
surviving report g within (1 - e) r_g <= x(g) <= (1 + e) r_g, and condition (R): either at
least two markets are unreported, or every market is reported and every report has at least
two markets. Then for market j and threshold t:

  * "j above t" is supported by a set S of surviving reports iff j is reported alone,
    (1 - e) r_j >= t and that report is in S;
  * "j below t" is supported by S iff sum_{h in S} w_h > 1 - t, with w_h = (1 - e) r_h for
    h other than j's report g, and w_g = 1 if (1 + e) r_g < t, else 0.

Corollary 1: the fewest lost reports that remove a conclusion (its breakdown number) is
found by removing the largest weights first. Corollary 2 (reports partition the markets):
a paired 'below' conclusion with (1 + e) r_g < t survives every single lost report iff
e < e* = (t - r_g) / (1 - r_g), and e* <= t.

This script checks, for every product, design, error level and threshold:
  1. the closed-form bounds (Lemma) against linear programming, for every set of surviving
     reports with at most two losses (all sets are used in steps 2-3 via the closed form);
  2. that the reports supporting each conclusion are exactly the weighted vote, by full
     enumeration of the 128 surviving sets;
  3. that greedy removal gives the enumerated breakdown number;
  4. Corollary 2 for the paired design;
  5. that 'breakdown number >= 2' reproduces the recorded robust-decision counts at e = 0
     and the report-error analysis (revision_results/brazzaville_report_error) at e = 5, 10%;
  6. the Supplementary Methods counterexample: with nested reports a conclusion need not be
     a weighted vote (checked by linear programming over all 64 surviving sets).
"""
from pathlib import Path
from collections import Counter
from itertools import combinations
import argparse, csv, json, sys

import numpy as np
from scipy.optimize import linprog

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import RAW_SHA256, THRESHOLDS, DESIGNS, arrangement  # noqa: E402
from brazzaville_total_error import load, recorded_robust  # noqa: E402

ERRORS = (0.0, 0.05, 0.10)
IND, PAIRED = DESIGNS
M = 7
SETS = [frozenset(c) for k in range(M + 1) for c in combinations(range(M), k)]


def status(lo, hi, t):
    if lo >= t - 1e-10:
        return "above"
    if hi < t - 1e-10:
        return "below"
    return "unresolved"


def lemma(groups, r, e, S, n):
    owner = {j: i for i, g in enumerate(groups) for j in g}
    lo, hi = np.zeros(n), np.zeros(n)
    for j in range(n):
        g = owner.get(j)
        rest = sum((1 - e) * r[h] for h in S if h != g)
        hi[j] = min((1 + e) * r[g], 1 - rest) if g in S else 1 - rest
        lo[j] = (1 - e) * r[g] if (g in S and len(groups[g]) == 1) else 0.0
    return lo, hi


def lp(groups, r, e, S, n):
    rows, rhs = [], []
    for i in S:
        a = np.zeros(n); a[groups[i]] = 1.0
        rows += [a, -a]; rhs += [(1 + e) * r[i], -(1 - e) * r[i]]
    kw = dict(A_eq=np.ones((1, n)), b_eq=[1.0], bounds=(0, None), method="highs")
    if rows:
        kw.update(A_ub=np.vstack(rows), b_ub=np.array(rhs))
    lo, hi = np.zeros(n), np.zeros(n)
    for j in range(n):
        c = np.zeros(n); c[j] = 1.0
        a, z = linprog(c, **kw), linprog(-c, **kw)
        assert a.success and z.success
        lo[j], hi[j] = a.fun, -z.fun
    return lo, hi


def greedy(w, q):
    total, k = sum(w), 0
    for x in sorted(w, reverse=True):
        if total <= q + 1e-12:
            return k
        total -= x; k += 1
    return k


def nested_counterexample():
    """Markets a, b, c, d, y, z; exact reports P={a,b}, P1={a}, P2={b}, Q={c,d}, Q1={c}, Q2={d}."""
    x = np.array([0.2, 0.2, 0.2, 0.2, 0.1, 0.1])
    groups = [[0, 1], [0], [1], [2, 3], [2], [3]]
    r = [float(x[g].sum()) for g in groups]
    sets = [frozenset(c) for k in range(7) for c in combinations(range(6), k)]
    F = {S for S in sets if status(*[b[4] for b in lp(groups, r, 0.0, S, 6)], 0.3) == "below"}
    P, P1, P2, Q, Q1, Q2 = range(6)
    expected = {S for S in sets if (P in S or {P1, P2} <= S) and (Q in S or {Q1, Q2} <= S)}
    assert F == expected
    t1, t2, f1, f2 = frozenset({P, Q}), frozenset({P1, P2, Q1, Q2}), frozenset({P, P1, Q1}), frozenset({Q, P2, Q2})
    assert t1 in F and t2 in F and f1 not in F and f2 not in F
    assert Counter(t1) + Counter(t2) == Counter(f1) + Counter(f2)    # same reports: no weighted vote exists
    return {"markets": "a, b, c, d, y, z", "shares": x.tolist(),
            "reports": ["P={a,b}", "P1={a}", "P2={b}", "Q={c,d}", "Q1={c}", "Q2={d}"],
            "conclusion": "y below 0.3", "supporting_sets": len(F), "matches_and_of_two_regions": True,
            "weighted_vote_impossible": True}


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    totals, markets, products = load(inputs_dir)
    n = len(markets)
    lp_sets = [S for S in SETS if len(S) >= M - 2]
    max_gap, lp_solves, rows = 0.0, 0, []
    summary = {}
    for e in ERRORS:
        for design in DESIGNS:
            dist, robust, estar_max = Counter(), Counter(), {}
            for p in products:
                train = np.array([totals["Rainy", p, m] for m in markets])
                dry = np.array([totals["Dry", p, m] for m in markets])
                if train.sum() <= 0 or dry.sum() <= 0:
                    continue
                ref = dry / dry.sum()
                _, groups = arrangement(markets, train, design)
                r = [float(ref[g].sum()) for g in groups]
                owner = {j: i for i, g in enumerate(groups) for j in g}
                bounds = {S: lemma(groups, r, e, S, n) for S in SETS}
                for S in lp_sets:                                            # 1. Lemma vs LP
                    a, b = bounds[S], lp(groups, r, e, S, n)
                    gap = float(max(np.abs(a[0] - b[0]).max(), np.abs(a[1] - b[1]).max()))
                    assert gap < 1e-8, (e, design, p, sorted(S), gap)
                    max_gap = max(max_gap, gap); lp_solves += 2 * n
                full = frozenset(range(M))
                for j in range(n):
                    g = owner.get(j)
                    for t in THRESHOLDS:
                        s = status(bounds[full][0][j], bounds[full][1][j], t)
                        if s == "unresolved":
                            continue
                        F = {S for S in SETS if status(bounds[S][0][j], bounds[S][1][j], t) == s}
                        b_enum = min(M - len(S) for S in SETS if S not in F)
                        if s == "above":                                     # 2. vote, 'above'
                            assert len(groups[g]) == 1 and F == {S for S in SETS if g in S}
                            w, q = [1.0 if h == g else 0.0 for h in range(M)], 0.5
                        else:                                                # 2. vote, 'below'
                            w = [(1 - e) * r[h] for h in range(M)]
                            if g is not None:
                                w[g] = 1.0 if (1 + e) * r[g] < t else 0.0
                            q = 1 - t
                            assert F == {S for S in SETS if sum(w[h] for h in S) > q + 1e-12}, (e, design, p, j, t)
                        b_greedy = greedy(w, q)
                        assert b_greedy == b_enum, (e, design, p, j, t)      # 3. greedy
                        estar = None
                        if design == PAIRED and s == "below" and (1 + e) * r[g] < t:   # 4. Corollary 2
                            estar = (t - r[g]) / (1 - r[g])
                            assert (b_enum >= 2) == (e < estar - 1e-12) and estar <= t + 1e-15
                            key = f"{int(100 * t)}pct"
                            estar_max[key] = max(estar_max.get(key, 0.0), estar)
                        dist[s, b_enum] += 1
                        robust[t] += b_enum >= 2
                        rows.append({"relative_report_error": e, "design": design, "product": p, "market": markets[j],
                                     "threshold": t, "conclusion": s, "breakdown_enumerated": b_enum,
                                     "breakdown_greedy": b_greedy,
                                     "paired_required_precision": "" if estar is None else round(estar, 12)})
            summary.setdefault(f"error_{int(round(100 * e))}pct", {})[design] = {
                "conclusions": sum(dist.values()),
                "breakdown_distribution": {f"{s}_{b}": c for (s, b), c in sorted(dist.items())},
                "survive_any_single_loss": {f"{int(100 * t)}pct": robust[t] for t in THRESHOLDS},
                "paired_max_required_precision": estar_max if design == PAIRED else None}
            print(f"e={e:.0%} {design}: {sum(dist.values())} conclusions; breakdown {dict(sorted(dist.items()))}", flush=True)

    rec = recorded_robust(recorded_dir)                                      # 5. cross-checks
    rep = json.loads((HERE.parent / "revision_results" / "brazzaville_report_error" / "RESULTS.json")
                     .read_text(encoding="utf-8"))["results"]
    for design in DESIGNS:
        for t in THRESHOLDS:
            key = f"{int(100 * t)}pct"
            assert summary["error_0pct"][design]["survive_any_single_loss"][key] == rec[design, t], (design, t)
            for e in ERRORS:
                ek = f"error_{int(round(100 * e))}pct"
                assert summary[ek][design]["survive_any_single_loss"][key] == rep[ek][design]["robust_resolved"][key], (ek, design, t)
    counterexample = nested_counterexample()                                 # 6. nested reports
    with (out / "breakdown_numbers.csv").open("w", encoding="utf-8", newline="") as fh:
        wr = csv.DictWriter(fh, fieldnames=list(rows[0])); wr.writeheader(); wr.writerows(rows)
    result = {"title": "Threshold conclusions as weighted votes over reports (Brazzaville designs)",
              "status": "Mathematical result checked on the retrospective Brazzaville comparison; not field validation",
              "raw_sha256": RAW_SHA256, "relative_report_errors": list(ERRORS), "thresholds": list(THRESHOLDS),
              "checks": {"lemma_vs_lp_sets_per_case": len(lp_sets), "lp_solves": lp_solves,
                         "maximum_lp_closed_form_gap": max_gap, "surviving_sets_enumerated_per_case": len(SETS),
                         "weighted_vote_equals_enumerated_support": True, "greedy_equals_enumerated_breakdown": True,
                         "corollary_2_holds": True, "error_0_reproduces_recorded_robust_counts": True,
                         "reproduces_report_error_analysis_at_5_and_10pct": True},
              "nested_counterexample": counterexample,
              "results": summary}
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
