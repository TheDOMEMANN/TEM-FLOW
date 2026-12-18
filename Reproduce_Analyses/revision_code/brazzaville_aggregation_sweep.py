"""Brazzaville aggregation sweep for the Array revision (Reviewer 1, point 13).

The 14 retail markets are reported in k disjoint groups (k = 1, 2, 3, 4, 7, 14),
one report per group, and the archived Dry-season sample total is retained.
For every product, every grouping and every single-report loss, conditional
bounds on each market's share of the total are computed in closed form and
checked against a linear program. Decision resolution at the fixed thresholds
(5, 10, 25, 50 percent) is reported alongside width.

Closed form. With an exact total and disjoint groups, a single lost group total
is recovered by conservation (total minus the surviving groups). Each market in
a group of two or more members then lies in [0, group total]; a market alone in
its group is fixed at its value (lower = upper), as in exact_bounds in
african_reporting.py. Fourteen single-market reports therefore give zero width.

Grouping rules (markets ranked by Rainy-season volume, largest first, ties by
market name, as in african_reporting.arrangement):
  consecutive  the ranked list is cut into k consecutive blocks whose sizes
               differ by at most one, larger blocks first (k=3: 5/5/4; k=4: 4/4/3/3).
  folded       ranked markets are dealt to groups 1..k, then k..1, and so on
               (boustrophedon). For k=7 this is the manuscript's paired design
               (largest with smallest), and its decisions are checked against the
               recorded Table 3 results.

This is retrospective scenario evaluation on derived survey quantities, not
independent field validation.
"""
from pathlib import Path
from collections import Counter, defaultdict
import argparse, csv, hashlib, json, statistics, sys

import numpy as np
from scipy.optimize import linprog

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import RAW_NAME, RAW_SHA256, THRESHOLDS, status  # noqa: E402

GROUP_COUNTS = (1, 2, 3, 4, 7, 14)
RULES = ("consecutive", "folded")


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


def groups_for(ranked, k, rule):
    n = len(ranked)
    if rule == "consecutive":
        base, rem = divmod(n, k)
        out, i = [], 0
        for b in range(k):
            size = base + (1 if b < rem else 0)
            out.append(ranked[i:i + size]); i += size
        return out
    out = [[] for _ in range(k)]
    for pos, j in enumerate(ranked):
        lap, offset = divmod(pos, k)
        out[offset if lap % 2 == 0 else k - 1 - offset].append(j)
    return out


def exact_bounds(reference, groups, lost):
    """Bounds on each market share given disjoint group reports and the exact total.

    `lost` is the index of the erased group report, or None. The erased total
    is recovered as the archived total minus the surviving group totals.
    """
    totals = [float(sum(reference[j] for j in g)) for g in groups]
    if lost is not None:
        totals[lost] = 1.0 - sum(t for i, t in enumerate(totals) if i != lost)
    lower = np.zeros(len(reference)); upper = np.zeros(len(reference))
    for g, t in zip(groups, totals):
        upper[g] = t
        if len(g) == 1:
            lower[g] = t
    return lower, upper


def lp_bounds(reference, groups, lost):
    n = len(reference)
    rows = [np.ones(n)]; rhs = [1.0]
    for i, g in enumerate(groups):
        if i == lost:
            continue
        r = np.zeros(n); r[g] = 1.0
        rows.append(r); rhs.append(float(sum(reference[j] for j in g)))
    A, b = np.vstack(rows), np.array(rhs)
    lo, hi = np.zeros(n), np.zeros(n)
    for j in range(n):
        c = np.zeros(n); c[j] = 1.0
        a = linprog(c, A_eq=A, b_eq=b, bounds=(0, None), method="highs")
        z = linprog(-c, A_eq=A, b_eq=b, bounds=(0, None), method="highs")
        assert a.success and z.success
        lo[j], hi[j] = a.fun, -z.fun
    return lo, hi


def recorded_paired_robust(recorded_dir):
    """Robust above/below counts for the paired design from recorded Table 3 output."""
    out = {}
    with (Path(recorded_dir) / "product_thresholds.csv").open(encoding="utf-8", newline="") as fh:
        for row in csv.DictReader(fh):
            if row["design"] != "seven_paired_market_groups":
                continue
            key = float(row["threshold_share"])
            a, b = out.get(key, (0, 0))
            out[key] = (a + int(row["robust_above"]), b + int(row["robust_below"]))
    return out


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    totals, markets, products = load(inputs_dir)
    n = len(markets)
    assert n == 14
    max_lp_gap = 0.0
    lp_solves = 0
    product_rows = []
    sweep = []
    used_products = []
    for rule in RULES:
        for k in GROUP_COUNTS:
            worst_widths = []
            robust = {t: Counter() for t in THRESHOLDS}
            sizes = None
            for p in products:
                train = np.array([totals["Rainy", p, m] for m in markets])
                dry = np.array([totals["Dry", p, m] for m in markets])
                if train.sum() <= 0 or dry.sum() <= 0:
                    continue
                if p not in used_products:
                    used_products.append(p)
                ref = dry / dry.sum()
                ranked = sorted(range(n), key=lambda j: (-train[j], markets[j]))
                groups = groups_for(ranked, k, rule)
                sizes = [len(g) for g in groups]
                scenario_widths = []
                statuses = {t: [] for t in THRESHOLDS}
                for lost in [None] + list(range(k)):
                    lo, hi = exact_bounds(ref, groups, lost)
                    plo, phi = lp_bounds(ref, groups, lost)
                    gap = float(max(np.max(np.abs(lo - plo)), np.max(np.abs(hi - phi))))
                    assert gap < 1e-8, (rule, k, p, lost, gap)
                    max_lp_gap = max(max_lp_gap, gap); lp_solves += 2 * n
                    assert np.all(lo - 1e-9 <= ref) and np.all(ref <= hi + 1e-9)
                    scenario_widths.append(float(np.mean(hi - lo)))
                    for t in THRESHOLDS:
                        statuses[t].append([status(lo[j], hi[j], t) for j in range(n)])
                worst = max(scenario_widths[1:])
                worst_widths.append(worst)
                row = {"rule": rule, "reports": k, "product": p,
                       "group_sizes": "/".join(map(str, sizes)),
                       "no_loss_mean_width_share": scenario_widths[0],
                       "worst_single_loss_mean_width_share": worst}
                for t in THRESHOLDS:
                    per_market = []
                    for j in range(n):
                        unique = {s[j] for s in statuses[t]}
                        per_market.append(next(iter(unique)) if len(unique) == 1 and "unresolved" not in unique else "unresolved")
                    c = Counter(per_market)
                    robust[t]["above"] += c["above"]; robust[t]["below"] += c["below"]
                    row[f"robust_above_{int(100 * t)}pct"] = c["above"]
                    row[f"robust_below_{int(100 * t)}pct"] = c["below"]
                product_rows.append(row)
            entry = {"rule": rule, "reports": k, "group_sizes": "/".join(map(str, sizes)),
                     "products": len(worst_widths),
                     "worst_single_loss_mean_width_median_pct": round(statistics.median(worst_widths) * 100, 2),
                     "worst_single_loss_mean_width_range_pct": [round(min(worst_widths) * 100, 2),
                                                                round(max(worst_widths) * 100, 2)],
                     "robust_decisions": {f"{int(100 * t)}pct": {"above": robust[t]["above"],
                                                                  "below": robust[t]["below"],
                                                                  "resolved": robust[t]["above"] + robust[t]["below"],
                                                                  "market_product_cells": n * len(worst_widths)}
                                          for t in THRESHOLDS}}
            sweep.append(entry)
            print(f"{rule:>11} k={k:>2}: worst-loss width median {entry['worst_single_loss_mean_width_median_pct']:6.2f}%  "
                  f"robust at 10%: {entry['robust_decisions']['10pct']['resolved']} of {n * len(worst_widths)}", flush=True)

    # Cross-checks against the original submission.
    by = {(e["rule"], e["reports"]): e for e in sweep}
    for rule in RULES:
        assert by[rule, 14]["worst_single_loss_mean_width_range_pct"] == [0.0, 0.0]
        assert by[rule, 1]["worst_single_loss_mean_width_range_pct"] == [100.0, 100.0]
    folded7 = by["folded", 7]
    assert folded7["worst_single_loss_mean_width_range_pct"] == [14.29, 14.29]
    recorded = recorded_paired_robust(recorded_dir)
    for t in THRESHOLDS:
        got = folded7["robust_decisions"][f"{int(100 * t)}pct"]
        assert (got["above"], got["below"]) == recorded[t], ("folded k=7 differs from recorded paired design", t)

    result = {
        "title": "Brazzaville aggregation sweep: report grouping versus width and decision resolution",
        "status": "Retrospective scenario evaluation; not independent field validation",
        "raw_sha256": RAW_SHA256, "markets": n, "products": used_products,
        "thresholds": list(THRESHOLDS), "group_counts": list(GROUP_COUNTS),
        "grouping_rules": {
            "ranking": "Markets ranked by Rainy-season volume, largest first; ties broken by market name.",
            "consecutive": "Ranked list cut into k consecutive blocks; sizes differ by at most one, larger blocks first.",
            "folded": "Ranked markets dealt to groups 1..k then k..1 (boustrophedon); k=7 equals the manuscript's paired design."},
        "bounds_rule": ("Exact archived total retained. A single lost group total is recovered by conservation. "
                        "Markets in groups of two or more lie in [0, group total]; a market alone in its group is fixed at its value."),
        "correction": ("An earlier local version gave single-market groups the range [0, value] instead of fixing them, "
                       "which reported 7.14% for 14 reports; the correct width is 0%."),
        "sweep": sweep,
        "validation": {"lp_solves": lp_solves, "maximum_lp_absolute_gap_share": max_lp_gap,
                       "folded_k7_matches_recorded_paired_robust_decisions": True},
    }
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with (out / "product_rows.csv").open("w", encoding="utf-8", newline="") as fh:
        w = csv.DictWriter(fh, fieldnames=list(product_rows[0])); w.writeheader(); w.writerows(product_rows)
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=root / "inputs" / "brazzaville")
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "african_reporting")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs, a.recorded)
