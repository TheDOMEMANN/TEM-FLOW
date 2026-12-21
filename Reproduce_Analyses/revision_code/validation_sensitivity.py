"""Post-hoc sensitivity analyses of the FEWS NET validation (not in protocol v1.0.0).

These checks were specified after the protocol results were known, in response to
an internal critical reading. They do not replace any protocol result; the
protocol analysis (validation_fewsnet.py) is unchanged. They answer five questions:

  A. How much of the V1 full-set coverage comes from groups with only two
     fit-period partners (anchor + one named partner), where the remainder has a
     single named destination?
  B. How wide is the full-set coverage interval when months of the same group
     are treated as dependent (cluster bootstrap over groups)?
  C. Consistent missing-data rule: the protocol says "No Data" means not
     recorded, yet its primary rule counts a product with no Published row on
     an active lane as zero, including products with an explicit "No Data" row.
     Here a month is evaluable only if no fit lane carries an explicit
     "No Data" row for the group's product; a product with no row at all on an
     active lane still counts as zero.
  D. Alternative time splits, including one fitted after the monitoring network
     changed in late 2022.
  E. V2 record loss counted only when the crossing published nothing at all in
     the month (a recording gap), rather than whenever a lane had no Published
     row (which also happens when there was no trade).
"""
from pathlib import Path
from collections import defaultdict
import argparse, json, statistics, sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_fewsnet as vf  # noqa: E402

SPLITS = {
    "protocol": (("2019-01", "2021-12"), ("2022-01", "2022-12"), ("2023-01", "2025-02")),
    "shifted_one_year": (("2020-01", "2022-12"), ("2023-01", "2023-12"), ("2024-01", "2025-02")),
    "after_network_change": (("2022-10", "2023-09"), ("2023-10", "2024-06"), ("2024-07", "2025-02")),
}
BOOT = 10000; SEED = 20261221


def with_split(split):
    vf.FIT, vf.CAL, vf.TEST = split


def explicit_nodata(d):
    """(lane, product, month) triples with an explicit non-Published row and no Published row."""
    pub = set(map(tuple, d[d.pub][["lane", "product", "m"]].drop_duplicates().itertuples(index=False)))
    nod = set(map(tuple, d[~d.pub][["lane", "product", "m"]].drop_duplicates().itertuples(index=False)))
    return nod - pub


def consistent_filter(groups, nodata, direction):
    out = {}
    for key, g in groups.items():
        prod = key[2]
        cases = {m: c for m, c in g["cases"].items()
                 if not any((lane, prod, m) in nodata for lane in g["fit_lanes"])}
        out[key] = dict(g, cases=cases)
    return out


def fullset_cases(groups, tv):
    rows = []
    for key, g in groups.items():
        for m, (split, N, R, y) in g["cases"].items():
            if split == "test" and R > 0:
                rows.append({"group": "|".join(key), "focal": key[1], "fit_partners": len(g["names"]),  # anchor + named
                             "inside": bool(np.abs(y / R - g["p"]).sum() / 2 <= tv + vf.TOL)})
    return rows


def cluster_ci(rows, rng):
    by = defaultdict(list)
    for r in rows:
        by[r["group"]].append(r["inside"])
    keys = list(by); arr = [np.array(by[k], float) for k in keys]
    est = []
    for _ in range(BOOT):
        pick = rng.integers(0, len(keys), len(keys))
        num = sum(arr[i].sum() for i in pick); den = sum(len(arr[i]) for i in pick)
        est.append(num / den)
    return [float(np.quantile(est, 0.025)), float(np.quantile(est, 0.975))]


def summarise(rows, rng=None):
    if not rows:
        return None
    k = sum(r["inside"] for r in rows); n = len(rows)
    out = {"cases": n, "groups": len({r["group"] for r in rows}), "full_set_coverage": k / n,
           "wilson95": vf.wilson(k, n)}
    if rng is not None:
        out["cluster_bootstrap95"] = cluster_ci(rows, rng)
    return out


def crossing_loss(d, lanes, start, end):
    """Count a lane as lost only if its crossing (reporting country + border point) published nothing."""
    pub = d[d.pub]
    lane_active = set(map(tuple, pub[["lane", "m"]].drop_duplicates().itertuples(index=False)))
    cross = lambda lane: "|".join(lane.split("|")[:2])
    cross_active = {(cross(l), m) for l, m in lane_active}
    months = pd.period_range(start, end, freq="M")
    lost_any, lost_gap = [], []
    for m in months:
        lost_any.append(sum((l, m) not in lane_active for l in lanes))
        lost_gap.append(sum((cross(l), m) not in cross_active for l in lanes))
    share = lambda v: sum(x <= 1 for x in v) / len(v)
    return {"lanes": len(lanes), "months": len(months),
            "within_single_loss_any_inactive_lane": share(lost_any),
            "within_single_loss_crossing_silent_only": share(lost_gap),
            "lane_months_inactive": int(sum(lost_any)), "lane_months_crossing_silent": int(sum(lost_gap))}


def run(output_dir, inputs_dir, recorded_dir=None):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    d, _ = vf.load(inputs_dir)
    nodata = explicit_nodata(d)
    rng = np.random.default_rng(SEED)
    res = {"title": "Post-hoc sensitivity analyses of the FEWS NET validation (not in protocol v1.0.0)",
           "bootstrap": {"replicates": BOOT, "seed": SEED, "unit": "group (direction, focal country, product)"},
           "splits": SPLITS}
    A, C, D = {}, {}, {}
    for name, split in SPLITS.items():
        with_split(split)
        for direction in ("outbound", "inbound"):
            for rule in ("primary", "consistent_no_data"):
                groups = vf.build_groups(d, direction, strict=False)
                if rule == "consistent_no_data":
                    groups = consistent_filter(groups, nodata, direction)
                ev = vf.evaluate(groups)
                if ev is None:
                    D[f"{name}|{direction}|{rule}"] = None
                    continue
                summary, _ = ev
                rows = fullset_cases(groups, summary["tv_radius"])
                s = summarise(rows, rng if name == "protocol" else None)
                s["tv_radius"] = summary["tv_radius"]; s["calibration_cases"] = summary["calibration_cases"]
                s["by_focal_country"] = {f: summarise([r for r in rows if r["focal"] == f])
                                         for f in sorted({r["focal"] for r in rows})}
                s["resolved_wrong"] = {str(x["threshold"]): [x["resolved_fraction"], x["wrong"]]
                                       for x in summary["decisions"] if x["method"] == "temflow_tv"}
                D[f"{name}|{direction}|{rule}"] = s
                if name == "protocol" and rule == "primary":
                    A[direction] = {"two_partner_groups": summarise([r for r in rows if r["fit_partners"] == 2]),
                                    "three_or_more_partner_groups": summarise([r for r in rows if r["fit_partners"] >= 3]),
                                    "all": s}
                    lanes_by_focal = defaultdict(set)
                    for (_, focal, _), g in groups.items():
                        lanes_by_focal[focal] |= set(g["fit_lanes"])
                    for focal, lanes in sorted(lanes_by_focal.items()):
                        C[f"{direction}|{focal}"] = crossing_loss(d, sorted(lanes), "2019-01", "2025-02")
                print(f"{name:22s} {direction:8s} {rule:19s} radius {s['tv_radius']:.3f} full-set "
                      f"{s['full_set_coverage'] * 100:6.2f}% of {s['cases']:4d}"
                      + (f" cluster95 [{s['cluster_bootstrap95'][0] * 100:.1f}, {s['cluster_bootstrap95'][1] * 100:.1f}]"
                         if "cluster_bootstrap95" in s else ""), flush=True)
    with_split(SPLITS["protocol"])
    res["A_partner_count"] = A; res["BCD_splits_rules"] = D; res["E_record_loss_crossing_level"] = C
    for direction, a in A.items():
        print(direction, "two-partner", a["two_partner_groups"]["full_set_coverage"], a["two_partner_groups"]["cases"],
              "| 3+", a["three_or_more_partner_groups"] and (a["three_or_more_partner_groups"]["full_set_coverage"],
                                                             a["three_or_more_partner_groups"]["cases"]))
    for k, v in C.items():
        print("E", k, f"single-loss share: any inactive {v['within_single_loss_any_inactive_lane'] * 100:.1f}% | "
                      f"crossing silent only {v['within_single_loss_crossing_silent_only'] * 100:.1f}%")
    (out / "RESULTS.json").write_text(json.dumps(res, indent=2, default=str) + "\n", encoding="utf-8")
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=HERE.parent / "inputs" / "validation")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs)
