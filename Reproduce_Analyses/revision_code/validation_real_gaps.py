"""Real-gap replay (validation_protocol/REAL_GAP_PROTOCOL.txt, v1.0.0).

Real patterns of silent border crossings in the FEWS NET records are imposed on
months in which every record exists, so the true allocation is known. TEM-FLOW
bounds (lost mass carried as unnamed, its size bounded by a calibrated
historical share) are compared with the truth and with two comparators: treating
silent crossings as zero flow (Naive) and retaining an exact total (Exact).
The protocol and its lock were committed before this file existed.
"""
from pathlib import Path
from collections import defaultdict
import argparse, hashlib, json, math, sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))
import validation_fewsnet as vf  # noqa: E402

PROTO = HERE.parent / "validation_protocol" / "REAL_GAP_PROTOCOL.txt"
LOCK = HERE.parent / "validation_protocol" / "REAL_GAP_PROTOCOL_LOCK.json"
SPLITS = {"primary": (("2019-01", "2021-12"), ("2022-01", "2022-12"), ("2023-01", "2025-02")),
          "secondary": (("2022-10", "2023-09"), ("2023-10", "2024-06"), ("2024-07", "2025-02"))}
PATTERN_SPAN = ("2019-01", "2025-02")
THRESHOLDS = (0.05, 0.10, 0.25, 0.50)
BOOT, SEED, TOL = 10000, 20261221, 1e-9


def inside(m, span):
    return pd.Period(span[0], "M") <= m <= pd.Period(span[1], "M")


def crossing(lane):
    return "|".join(lane.split("|")[:2])


def build(d, direction, split):
    fit_span, cal_span, test_span = split
    focal_col, partner_col = ("source", "destination") if direction == "outbound" else ("destination", "source")
    pub = d[d.pub]
    silent_months = defaultdict(set)                         # crossing -> months with no Published row
    active = set(zip(pub.lane.map(crossing), pub.m))
    months = pd.period_range(*PATTERN_SPAN, freq="M")
    crossings = set(d.lane.map(crossing))
    for c in crossings:
        for m in months:
            if (c, m) not in active:
                silent_months[c].add(m)
    groups = []
    own = pub[pub.reporting_country == pub[focal_col]]
    for (focal, prod), g in own.groupby([focal_col, "product"]):
        fit = g[g.m.map(lambda m: inside(m, fit_span))]
        fkg = fit.groupby("lane").kg.sum(); fkg = fkg[fkg > 0]
        lanes = sorted(fkg.index)
        partner = {l: g[g.lane == l][partner_col].iloc[0] for l in lanes}
        if len(lanes) < 2 or len(set(partner.values())) < 2:
            continue
        patterns = set()
        for m in months:
            G = frozenset(l for l in lanes if m in silent_months[crossing(l)])
            if G and len(G) < len(lanes):
                patterns.add(G)
        if not patterns:
            continue
        by_month = g[g.lane.isin(lanes)].groupby(["m", "lane"]).kg.sum()
        present = set(g[g.lane.isin(lanes)][["m", "lane"]].itertuples(index=False, name=None))
        cases = []
        for m in sorted(set(g.m)):
            split_name = "cal" if inside(m, cal_span) else ("test" if inside(m, test_span) else None)
            if split_name is None or not all((m, l) in present for l in lanes):
                continue
            a = {l: float(by_month.get((m, l), 0.0)) for l in lanes}
            N = sum(a.values())
            if N <= 0:
                continue
            cases.append((split_name, m, a, N))
        if cases:
            groups.append({"key": (direction, focal, prod), "lanes": lanes, "partner": partner,
                           "fit_kg": fkg.to_dict(), "patterns": sorted(patterns, key=sorted), "cases": cases})
    return groups


def share_bounds(O, S, lost_partners, partners, L_lo, L_hi):
    lo, hi = {}, {}
    sole = len(lost_partners) == 1
    for p in partners:
        if p not in lost_partners:
            lo[p] = 0.0 if math.isinf(L_hi) else O[p] / (S + L_hi)
            hi[p] = O[p] / (S + L_lo)
        elif sole:
            lo[p] = (O[p] + L_lo) / (S + L_lo)
            hi[p] = 1.0 if math.isinf(L_hi) else (O[p] + L_hi) / (S + L_hi)
        else:
            lo[p] = 0.0 if math.isinf(L_hi) else O[p] / (S + L_hi)
            hi[p] = 1.0 if math.isinf(L_hi) else (O[p] + L_hi) / (S + L_hi)
    return lo, hi


def evaluate(groups):
    scores = []
    for g in groups:
        tot_fit = sum(g["fit_kg"].values())
        for split, m, a, N in g["cases"]:
            if split != "cal":
                continue
            for G in g["patterns"]:
                f = sum(a[l] for l in G) / N
                scores.append(abs(f - sum(g["fit_kg"][l] for l in G) / tot_fit))
    if not scores:
        return None
    rho = vf.quantile(scores)
    rows, concl = [], []
    for g in groups:
        tot_fit = sum(g["fit_kg"].values())
        partners = sorted(set(g["partner"].values()))
        gid = "|".join(g["key"])
        for split, m, a, N in g["cases"]:
            if split != "test":
                continue
            truth = {p: sum(a[l] for l in g["lanes"] if g["partner"][l] == p) / N for p in partners}
            for G in g["patterns"]:
                S = sum(a[l] for l in g["lanes"] if l not in G)
                O = {p: sum(a[l] for l in g["lanes"] if g["partner"][l] == p and l not in G) for p in partners}
                lost_p = {g["partner"][l] for l in G}
                f = (N - S) / N; fh = sum(g["fit_kg"][l] for l in G) / tot_fit
                f_lo, f_hi = max(0.0, fh - rho), fh + rho
                if S <= 0:
                    L_lo, L_hi = (0.0 if f_lo == 0 else math.inf), math.inf
                else:
                    L_lo = S * f_lo / (1 - f_lo) if f_lo < 1 else math.inf
                    L_hi = S * f_hi / (1 - f_hi) if f_hi < 1 else math.inf
                L = N - S
                if S <= 0:
                    tem = ({p: 0.0 for p in partners}, {p: 1.0 for p in partners})
                else:
                    tem = share_bounds(O, S, lost_p, partners, L_lo, L_hi)
                exact = share_bounds(O, S, lost_p, partners, L, L) if S > 0 else tem
                naive = ({p: (O[p] / S if S > 0 else 0.0) for p in partners},) * 2
                joint = all(tem[0][p] - TOL <= truth[p] <= tem[1][p] + TOL for p in partners)
                rows.append({"group": gid, "month": str(m), "pattern_size": len(G), "lanes": len(g["lanes"]),
                             "f": f, "f_hat": fh, "f_covered": f_lo - TOL <= f <= f_hi + TOL,
                             "lost_unbounded": math.isinf(L_hi), "joint_covered": joint,
                             "exact_joint_covered": all(exact[0][p] - TOL <= truth[p] <= exact[1][p] + TOL for p in partners)})
                for t in THRESHOLDS:
                    for p in partners:
                        tr = truth[p] >= t - TOL
                        rec = {"group": gid, "threshold": t}
                        for name, (lo, hi) in (("temflow", tem), ("naive", naive), ("exact_total", exact)):
                            st = True if lo[p] >= t - TOL else (False if hi[p] < t - TOL else None)
                            rec[name] = st; rec[name + "_wrong"] = st is not None and st != tr
                        concl.append(rec)
    return rho, len(scores), rows, concl


def cluster_ci(rows, key, rng):
    by = defaultdict(list)
    for r in rows:
        by[r["group"]].append(float(r[key]))
    ks = list(by); arr = [np.array(by[k]) for k in ks]
    est = []
    for _ in range(BOOT):
        pick = rng.integers(0, len(ks), len(ks))
        est.append(sum(arr[i].sum() for i in pick) / sum(len(arr[i]) for i in pick))
    return [float(np.quantile(est, 0.025)), float(np.quantile(est, 0.975))]


def summarise(rho, ncal, rows, concl, rng):
    n = len(rows); k = sum(r["joint_covered"] for r in rows)
    out = {"radius_rho": rho, "calibration_scores": ncal, "test_cases": n,
           "groups": len({r["group"] for r in rows}), "test_months": len({(r["group"], r["month"]) for r in rows}),
           "joint_coverage": k / n if n else None, "joint_wilson95": vf.wilson(k, n),
           "joint_cluster_bootstrap95": cluster_ci(rows, "joint_covered", rng) if n else None,
           "lost_fraction_coverage": sum(r["f_covered"] for r in rows) / n if n else None,
           "share_cases_lost_mass_unbounded": sum(r["lost_unbounded"] for r in rows) / n if n else None,
           "exact_total_joint_coverage_check": sum(r["exact_joint_covered"] for r in rows) / n if n else None,
           "median_pattern_size": float(np.median([r["pattern_size"] for r in rows])) if n else None,
           "conclusions": {}}
    for t in THRESHOLDS:
        sub = [c for c in concl if c["threshold"] == t]
        row = {"partner_cases": len(sub)}
        for name in ("temflow", "naive", "exact_total"):
            res = [c for c in sub if c[name] is not None]
            row[name] = {"resolved": len(res), "resolved_fraction": len(res) / len(sub) if sub else None,
                         "wrong": sum(c[name + "_wrong"] for c in sub),
                         "wrong_fraction_of_resolved": (sum(c[name + "_wrong"] for c in sub) / len(res)) if res else None,
                         "resolved_and_correct_fraction": (sum(1 for c in res if not c[name + "_wrong"]) / len(sub)) if sub else None}
        out["conclusions"][str(t)] = row
    tot = {name: sum(out["conclusions"][str(t)][name]["wrong"] for t in THRESHOLDS) for name in ("temflow", "naive", "exact_total")}
    out["wrong_total"] = tot
    return out


def run(output_dir, inputs_dir, recorded_dir=None):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    lock = json.loads(LOCK.read_text(encoding="utf-8"))
    assert hashlib.sha256(PROTO.read_bytes()).hexdigest() == lock["protocol_sha256"], "protocol changed after lock"
    d, excluded = vf.load(inputs_dir)
    rng = np.random.default_rng(SEED)
    res = {"title": "Real-gap replay (REAL_GAP_PROTOCOL.txt v1.0.0)", "protocol_sha256": lock["protocol_sha256"],
           "series_months_excluded_for_conflict": excluded, "deviations_from_protocol": [], "results": {}}
    case_rows = []
    for sname, split in SPLITS.items():
        for direction in ("outbound", "inbound"):
            groups = build(d, direction, split)
            ev = evaluate(groups)
            key = f"{sname}|{direction}"
            if ev is None or not ev[2]:
                res["results"][key] = {"groups_built": len(groups), "test_cases": 0}
                print(key, "no evaluable cases", flush=True); continue
            rho, ncal, rows, concl = ev
            s = summarise(rho, ncal, rows, concl, rng); s["groups_built"] = len(groups)
            res["results"][key] = s
            case_rows += [dict(r, split=sname, direction=direction) for r in rows]
            print(f"{key:20s} rho {rho:.3f} ({ncal} cal) | {s['test_cases']} cases, {s['groups']} groups | joint "
                  f"{s['joint_coverage'] * 100:.1f}% cluster [{s['joint_cluster_bootstrap95'][0] * 100:.1f}, "
                  f"{s['joint_cluster_bootstrap95'][1] * 100:.1f}] | f-cov {s['lost_fraction_coverage'] * 100:.1f}% | "
                  f"unbounded {s['share_cases_lost_mass_unbounded'] * 100:.1f}% | exact check {s['exact_total_joint_coverage_check'] * 100:.1f}% | "
                  f"wrong T/N/E {s['wrong_total']}", flush=True)
            for t, c in s["conclusions"].items():
                print(f"   t={t}: resolved T {c['temflow']['resolved_fraction'] * 100:.1f}% wrong {c['temflow']['wrong']} | "
                      f"naive wrong {c['naive']['wrong']} of {c['partner_cases']} | exact resolved "
                      f"{c['exact_total']['resolved_fraction'] * 100:.1f}% wrong {c['exact_total']['wrong']}", flush=True)
    (out / "RESULTS.json").write_text(json.dumps(res, indent=2) + "\n", encoding="utf-8")
    pd.DataFrame(case_rows).to_csv(out / "REPLAY_CASES.csv", index=False, lineterminator="\n", float_format="%.10g")
    return res


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=HERE.parent / "inputs" / "validation")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs)
