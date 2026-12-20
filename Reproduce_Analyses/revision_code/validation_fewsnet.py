"""External-data validation on FEWS NET cross-border trade (protocol V1-V3).

Implements analyses V1 (out-of-sample interval test), V2 (observed record
loss) and V3 (monitoring cut) of validation_protocol/VALIDATION_PROTOCOL.txt,
version 1.0.0, which was committed before this code and before any outcome
was computed. Inputs are the CC BY FEWS NET files in inputs/validation; their
decompressed SHA-256 values are checked against the protocol lock.

The interval logic is that of decision_analysis.py (UK), applied to
(direction, focal country, product) groups instead of (source county,
channel); every total-variation interval is checked against the unchanged
production_compositional.py kernel.
"""
from pathlib import Path
from collections import defaultdict
import argparse, gzip, hashlib, io, json, math, statistics, sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))
from production_compositional import compositional_allocation  # noqa: E402

LOCK = HERE.parent / "validation_protocol" / "VALIDATION_PROTOCOL_LOCK.json"
FILES = {"uganda": "fewsnet_uganda_xbt.csv.gz", "malawi": "fewsnet_malawi_xbt.csv.gz",
         "tanzania": "fewsnet_tanzania_xbt.json.gz"}
FIT = ("2019-01", "2021-12"); CAL = ("2022-01", "2022-12"); TEST = ("2023-01", "2025-02")
THRESHOLDS = (0.05, 0.10, 0.25, 0.50)
UNRESOLVED = "UNRESOLVED_PARTNER"
TOL = 1e-8


def quantile(a, level=0.9):
    return sorted(a)[min(len(a), math.ceil((len(a) + 1) * level)) - 1]


def wilson(k, n, z=1.959963984540054):
    if n == 0:
        return [None, None]
    p = k / n; d = 1 + z * z / n
    c = (p + z * z / (2 * n)) / d; h = z * math.sqrt(p * (1 - p) / n + z * z / (4 * n * n)) / d
    return [c - h, c + h]


def load(inputs):
    lock = json.loads(LOCK.read_text(encoding="utf-8"))["inputs_content_sha256"]
    frames = []
    for key, name in FILES.items():
        raw = gzip.open(Path(inputs) / name).read()
        assert hashlib.sha256(raw).hexdigest() == lock[name], f"Unexpected input {name}"
        if name.endswith(".json.gz"):
            df = pd.DataFrame(json.loads(raw.decode("utf-8")))
        else:
            df = pd.read_csv(io.BytesIO(raw), encoding="utf-8-sig", low_memory=False)
        frames.append(df.assign(_file=key))
    cols = [c for c in frames[0].columns if c != "_file"]
    d = pd.concat([f[cols + ["_file"]] for f in frames], ignore_index=True)
    key = ["dataseries", "period_date"]
    agg = d.groupby(key).agg(nv=("value", "nunique"), ns=("collection_status", "nunique"))
    bad = agg[(agg.nv > 1) | (agg.ns > 1)].index
    d = d.set_index(key)
    excluded = int(len(bad))
    d = d[~d.index.isin(bad)].reset_index().drop_duplicates(key)
    d = d[(d.indicator_name == "TradeFlowQuantity") & (d.common_unit == "kg") & (d.flow_type != "Transit")].copy()
    d["m"] = pd.to_datetime(d.period_date).dt.to_period("M")
    d["lane"] = (d.reporting_country + "|" + d.border_point.fillna("NATIONAL") + "|" + d.source + ">" + d.destination)
    d["pub"] = d.collection_status == "Published"
    d["kg"] = np.where(d.pub, d.common_unit_quantity.astype(float), 0.0)
    return d, excluded


def period(m, span):
    return pd.Period(span[0], "M") <= m <= pd.Period(span[1], "M")


def build_groups(d, direction, strict):
    focal, partner = ("source", "destination") if direction == "outbound" else ("destination", "source")
    active = set(map(tuple, d[d.pub][["lane", "m"]].drop_duplicates().itertuples(index=False)))
    pub = d[d.pub]
    groups = {}
    for (f, prod), g in pub.groupby([focal, "product"]):
        fit = g[g.m.map(lambda m: period(m, FIT))]
        kg = fit.groupby(partner).kg.sum(); kg = kg[kg > 0]
        if len(kg) < 2:
            continue
        anchor = sorted(kg.index, key=lambda x: (-kg[x], x))[0]
        vals = {p: v for p, v in kg.items() if p != anchor}
        names = sorted(vals) + [UNRESOLVED]; t = sum(vals.values())
        p_hat = np.array([vals.get(n, 0) / t if t else 1.0 for n in names])
        fit_lanes = sorted(set(fit.lane))
        cases = {}
        for m, gm in g.groupby("m"):
            split = "cal" if period(m, CAL) else ("test" if period(m, TEST) else None)
            if split is None:
                continue
            if not all((lane, m) in active for lane in fit_lanes):
                continue
            if strict and not set(fit_lanes) <= set(gm.lane):
                continue
            counts = gm.groupby(partner).kg.sum().to_dict()
            N = float(sum(counts.values()))
            if N <= 0:
                continue
            R = N - counts.get(anchor, 0.0)
            y = np.array([counts.get(n, 0.0) for n in names])
            y[-1] = sum(v for k, v in counts.items() if k != anchor and k not in names)
            assert abs(y.sum() - R) <= 1e-6 * max(1.0, N)
            cases[m] = (split, N, R, y)
        groups[direction, f, prod] = {"anchor": anchor, "names": names, "p": p_hat, "fit_lanes": fit_lanes, "cases": cases}
    return groups


def evaluate(groups):
    scores = {"tv": [], "box": []}
    for g in groups.values():
        for split, N, R, y in g["cases"].values():
            if split == "cal" and R > 0:
                delta = np.abs(y / R - g["p"])
                scores["tv"].append(float(delta.sum() / 2)); scores["box"].append(float(delta.max()))
    if not scores["tv"]:
        return None
    tv, box = quantile(scores["tv"]), quantile(scores["box"])
    records, joint, fullset = [], defaultdict(list), defaultdict(list)
    kernel_gap = 0.0; per_focal = defaultdict(lambda: {"full": [], "pos": []})
    for (direction, focal, prod), g in groups.items():
        names, p = g["names"], g["p"]; K = len(names)
        for m, (split, N, R, y) in sorted(g["cases"].items()):
            if split != "test":
                continue
            lo = np.maximum(0, p - tv) * R; hi = np.minimum(1, p + tv) * R
            if K == 1:
                lo[:] = R; hi[:] = R
            eng = compositional_allocation(remainder_mass=R, destinations=names, historical_shares=p.tolist(), epsilon=tv)
            kernel_gap = max(kernel_gap, float(np.max(np.abs(lo - [c.lower_mass for c in eng.coordinates]))),
                             float(np.max(np.abs(hi - [c.upper_mass for c in eng.coordinates]))))
            blo = np.maximum(0, p - box); bhi = np.minimum(1, p + box)
            bl = np.maximum(blo, 1 - (bhi.sum() - bhi)) * R; bu = np.minimum(bhi, 1 - (blo.sum() - blo)) * R
            info = (np.full(K, R) if K == 1 else np.zeros(K), np.full(K, R))
            for method, (l, u) in {"information_only": info, "temflow_tv": (lo, hi), "calibrated_box": (bl, bu)}.items():
                joint[method].append(bool(np.all(y >= l - TOL * max(1, R)) and np.all(y <= u + TOL * max(1, R))))
                for j, n in enumerate(names):
                    records.append({"method": method, "focal": focal, "product": prod, "month": str(m), "partner": n,
                                    "N": N, "R": R, "truth": float(y[j]), "lower": float(l[j]), "upper": float(u[j])})
            if R > 0:
                inside = bool(np.abs(y / R - p).sum() / 2 <= tv + TOL)
                fullset["temflow_tv"].append(inside); per_focal[focal]["full"].append(inside)
                fullset["calibrated_box"].append(bool(np.abs(y / R - p).max() <= box + TOL))
    assert kernel_gap <= 1e-6, kernel_gap
    covered = lambda x: x["lower"] - TOL * max(1, x["R"]) <= x["truth"] <= x["upper"] + TOL * max(1, x["R"])
    metrics, decisions = {}, []
    for method in ("information_only", "temflow_tv", "calibrated_box"):
        sub = [x for x in records if x["method"] == method]; pos = [x for x in sub if x["truth"] > 0]
        fs = fullset.get(method, [])
        metrics[method] = {
            "compartments": len(sub), "positive_compartments": len(pos),
            "positive_coverage": sum(map(covered, pos)) / len(pos) if pos else None,
            "all_coverage": sum(map(covered, sub)) / len(sub) if sub else None,
            "joint_coordinate_coverage": statistics.mean(joint[method]) if joint[method] else None,
            "full_set_cases": len(fs), "full_set_coverage": statistics.mean(fs) if fs else None,
            "full_set_wilson95": wilson(sum(fs), len(fs)) if fs else None,
            "median_positive_width_over_remainder": statistics.median((x["upper"] - x["lower"]) / x["R"] for x in pos if x["R"] > 0) if pos else None}
        for t in THRESHOLDS:
            resolved = wrong = above = 0
            for x in sub:
                thr = t * x["N"]
                state = 1 if x["lower"] >= thr - TOL * x["N"] else (0 if x["upper"] < thr - TOL * x["N"] else None)
                if state is not None:
                    resolved += 1; above += state; wrong += int(state != int(x["truth"] >= thr - TOL * x["N"]))
            decisions.append({"method": method, "threshold": t, "cases": len(sub), "resolved": resolved, "above": above,
                              "wrong": wrong, "resolved_fraction": resolved / len(sub) if sub else None})
    for x in records:
        if x["method"] == "temflow_tv" and x["truth"] > 0:
            per_focal[x["focal"]]["pos"].append(covered(x))
    focal_rows = {f: {"full_set_cases": len(v["full"]), "full_set_coverage": statistics.mean(v["full"]) if v["full"] else None,
                      "positive_compartments": len(v["pos"]), "positive_coverage": statistics.mean(v["pos"]) if v["pos"] else None}
                  for f, v in sorted(per_focal.items())}
    n_groups = sum(1 for g in groups.values() if any(s == "test" for s, *_ in g["cases"].values()))
    # Post-hoc diagnostic (not in the protocol): test cases whose remainder lies mostly with partners
    # that carried no mass in the fit period (UNRESOLVED), by focal country.
    unnamed = defaultdict(lambda: [0, 0])
    for (_, focal, _), g in groups.items():
        for split, N, R, y in g["cases"].values():
            if split == "test" and R > 0:
                unnamed[focal][0] += 1; unnamed[focal][1] += int(y[-1] / R > 0.5)
    return {"tv_radius": tv, "box_radius": box, "calibration_cases": len(scores["tv"]),
            "groups_with_test_cases": n_groups, "metrics": metrics, "decisions": decisions,
            "by_focal_country": focal_rows, "production_kernel_max_gap": kernel_gap,
            "posthoc_diagnostic_remainder_mostly_unnamed": {f: {"test_cases_R_positive": v[0], "over_half_unnamed": v[1]}
                                                            for f, v in sorted(unnamed.items())}}, records


def record_loss(d, lanes, start, end):
    active = set(map(tuple, d[d.pub][["lane", "m"]].drop_duplicates().itertuples(index=False)))
    months = pd.period_range(start, end, freq="M")
    lost = [sum((lane, m) not in active for lane in lanes) for m in months]
    dist = {"0": lost.count(0), "1": lost.count(1), "2": lost.count(2), "3+": sum(v >= 3 for v in lost)}
    per_lane = {lane: sum((lane, m) not in active for m in months) / len(months) for lane in lanes}
    return {"months": len(months), "lanes": len(lanes), "lost_lanes_distribution": dist,
            "share_months_within_single_loss": sum(v <= 1 for v in lost) / len(months),
            "share_months_two_or_more_lost": sum(v >= 2 for v in lost) / len(months),
            "per_lane_inactive_share": per_lane}


def run(output_dir, inputs_dir, recorded_dir=None):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    d, excluded = load(inputs_dir)
    v1, all_records = {}, []
    for rule in ("primary", "strict"):
        for direction in ("outbound", "inbound"):
            groups = build_groups(d, direction, strict=(rule == "strict"))
            res = evaluate(groups)
            if res is None:
                v1[f"{rule}_{direction}"] = None
                continue
            summary, records = res
            v1[f"{rule}_{direction}"] = summary
            if rule == "primary":
                all_records += [dict(r, direction=direction) for r in records]
                if direction == "outbound":
                    outbound_groups = groups
                else:
                    inbound_groups = groups
            m = summary["metrics"]["temflow_tv"]
            print(f"V1 {rule:>7} {direction:>8}: radius {summary['tv_radius']:.4f} ({summary['calibration_cases']} cal); "
                  f"test full-set {m['full_set_coverage'] * 100:.2f}% of {m['full_set_cases']} "
                  f"[{m['full_set_wilson95'][0] * 100:.1f}, {m['full_set_wilson95'][1] * 100:.1f}]; "
                  f"positive {m['positive_coverage'] * 100:.2f}% of {m['positive_compartments']}; "
                  f"joint {m['joint_coordinate_coverage'] * 100:.2f}%; median width {m['median_positive_width_over_remainder'] * 100:.2f}%; "
                  "resolved/wrong " + " ".join(f"{int(x['threshold'] * 100)}%:{x['resolved_fraction'] * 100:.1f}%/{x['wrong']}"
                                               for x in summary["decisions"] if x["method"] == "temflow_tv"), flush=True)

    v2 = {}
    for direction, groups in (("outbound", outbound_groups), ("inbound", inbound_groups)):
        lanes_by_focal = defaultdict(set)
        for (_, focal, _), g in groups.items():
            lanes_by_focal[focal] |= set(g["fit_lanes"])
        for focal, lanes in sorted(lanes_by_focal.items()):
            v2[f"{direction}|{focal}"] = record_loss(d, sorted(lanes), "2019-01", "2025-02")
    mw = d[(d.reporting_country == "Malawi") & d.m.map(lambda m: period(m, ("2018-05", "2024-12")))]
    mw_lanes = sorted(set(mw[mw.pub].lane))
    v2["malawi_panel_all"] = record_loss(d, mw_lanes, "2018-05", "2024-12")
    for fl in ("Export", "Import"):
        lanes = sorted(set(mw[mw.pub & (mw.flow_type == fl)].lane))
        v2[f"malawi_panel_{fl.lower()}"] = record_loss(d, lanes, "2018-05", "2024-12")
    for k, v in v2.items():
        print(f"V2 {k}: {v['lanes']} lanes, {v['months']} months, lost 0/1/2/3+ = "
              f"{'/'.join(str(x) for x in v['lost_lanes_distribution'].values())}; within single loss {v['share_months_within_single_loss'] * 100:.1f}%", flush=True)

    ug = d[(d.source == "Uganda") & d.pub]
    retained = sorted(set(ug[ug.m.map(lambda m: period(m, ("2025-03", "2026-10")))].lane))
    base = ug[ug.m.map(lambda m: period(m, ("2023-01", "2025-02")))]
    share = float(base[base.lane.isin(retained)].kg.sum() / base.kg.sum())
    dest_all = sorted(set(base.destination)); dest_kept = sorted(set(base[base.lane.isin(retained)].destination))
    by_dest = (base.groupby("destination").kg.sum() / base.kg.sum()).round(6).to_dict()
    v3 = {"retained_lanes": retained, "share_of_2023_2025_outbound_kg_on_retained_lanes": share,
          "destinations_2023_2025": dest_all, "destinations_with_a_retained_lane": dest_kept,
          "destinations_without_a_retained_lane": [x for x in dest_all if x not in dest_kept],
          "destination_shares_2023_2025": by_dest,
          "accounting_consequence": "Without an independent total, destination shares after the cut are not bounded by the records."}
    print(f"V3 Uganda: retained lanes {retained}; share of 2023-Feb 2025 outbound kg {share * 100:.2f}%; "
          f"destinations lost {v3['destinations_without_a_retained_lane']}", flush=True)

    result = {"title": "External-data validation on FEWS NET cross-border trade (protocol V1-V3)",
              "protocol": "validation_protocol/VALIDATION_PROTOCOL.txt v1.0.0",
              "protocol_sha256": json.loads(LOCK.read_text(encoding="utf-8"))["protocol_sha256"],
              "split": {"fit": FIT, "calibration": CAL, "test": TEST}, "thresholds": list(THRESHOLDS),
              "series_months_excluded_for_conflict": excluded,
              "deviations_from_protocol": [],
              "V1_interval_test": v1, "V2_observed_record_loss": v2, "V3_monitoring_cut": v3}
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    pd.DataFrame(all_records).to_csv(out / "V1_TEST_INTERVALS.csv", index=False, lineterminator="\n", float_format="%.10g")
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=root / "inputs" / "validation")
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "decision")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs, a.recorded)
