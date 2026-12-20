"""Recording precision from mirror records, FAOSTAT (protocol V4).

Implements analysis V4 of validation_protocol/VALIDATION_PROTOCOL.txt v1.0.0,
committed before this code and before any outcome was computed. For each
intra-African (exporter E, importer I, item, year), X is E's export quantity
to I and M is I's import quantity from E (tonnes), both positive and flagged
"A" (official). q = |M/X - 1| is the relative allowance a report X needs for
the second reading M to fall in [(1 - e)X, (1 + e)X]. The allowance e90 is
the calibration-year (2005-2016) quantile of q; its coverage is measured in
the test years (2017-2023).

The Brazzaville report-error analysis (brazzaville_report_error.py) is then
re-run with the staple e90 when e90 < 1, using its closed form, with an LP
check on every product for the no-loss and first-loss states.

Mirror gaps mix recording error with timing, transit and re-export; q measures
disagreement between two official records, not error against physical flows.
"""
from pathlib import Path
from collections import Counter
import argparse, gzip, hashlib, io, json, math, statistics, sys

import numpy as np
import pandas as pd

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE)); sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import THRESHOLDS as BZ_THRESHOLDS, DESIGNS, arrangement, status  # noqa: E402
from brazzaville_total_error import load as bz_load  # noqa: E402
from brazzaville_report_error import closed_form, lp  # noqa: E402

LOCK = HERE.parent / "validation_protocol" / "VALIDATION_PROTOCOL_LOCK.json"
NAME = "faostat_dtm_africa_intra_quantity.csv.gz"
CAL_YEARS = range(2005, 2017); TEST_YEARS = range(2017, 2024)
STAPLES = ("Maize (corn)", "Flour of maize", "Rice", "Rice, milled", "Rice, broken", "Husked rice", "Wheat",
           "Wheat and meslin flour", "Sorghum", "Millet", "Beans, dry", "Cow peas, dry", "Pigeon peas, dry",
           "Groundnuts, shelled", "Cassava, dry", "Flour of cassava", "Refined sugar",
           "Raw cane or beet sugar (centrifugal only)")


def quantile(a, level=0.9):
    a = sorted(a)
    return a[min(len(a), math.ceil((len(a) + 1) * level)) - 1]


def load_pairs(inputs):
    raw = gzip.open(Path(inputs) / NAME).read()
    lock = json.loads(LOCK.read_text(encoding="utf-8"))["inputs_content_sha256"]
    assert hashlib.sha256(raw).hexdigest() == lock[NAME], "Unexpected FAOSTAT input"
    d = pd.read_csv(io.BytesIO(raw), dtype=str, encoding="utf-8")
    years = [y for y in range(2005, 2024)]
    keep = ["Reporter Country Code (M49)", "Partner Country Code (M49)", "Item", "Element Code", "Unit"]
    v = d.melt(id_vars=keep, value_vars=[f"Y{y}" for y in years], var_name="Y", value_name="value")
    f = d.melt(id_vars=keep, value_vars=[f"Y{y}F" for y in years], var_name="YF", value_name="flag")
    v["flag"] = f["flag"].values
    v = v.dropna(subset=["value"]); v["value"] = v.value.astype(float); v["year"] = v.Y.str[1:].astype(int)
    v = v[v.Unit == "t"]
    rep, par = "Reporter Country Code (M49)", "Partner Country Code (M49)"
    X = v[v["Element Code"] == "5910"].rename(columns={rep: "E", par: "I", "value": "X", "flag": "fx"})
    M = v[v["Element Code"] == "5610"].rename(columns={rep: "I", par: "E", "value": "M", "flag": "fm"})
    k = ["E", "I", "Item", "year"]
    P = X[k + ["X", "fx"]].merge(M[k + ["M", "fm"]], on=k)
    P = P[(P.X > 0) & (P.M > 0) & (P.fx == "A") & (P.fm == "A")].copy()
    P["q"] = (P.M / P.X - 1).abs(); P["q_rev"] = (P.X / P.M - 1).abs()
    return P


def summarise(P, col, weight):
    cal, test = P[P.year.isin(CAL_YEARS)], P[P.year.isin(TEST_YEARS)]
    if len(cal) == 0 or len(test) == 0:
        return None
    e90 = float(quantile(cal[col].tolist()))
    covered = test[col] <= e90 + 1e-12
    w = test[weight]
    return {"calibration_pairs": int(len(cal)), "test_pairs": int(len(test)), "e90": e90,
            "test_coverage": float(covered.mean()), "test_coverage_tonnage_weighted": float(w[covered].sum() / w.sum()),
            "median_q_test": float(test[col].median()), "median_q_calibration": float(cal[col].median()),
            "share_q_le_5pct_test": float((test[col] <= 0.05).mean()),
            "share_q_le_10pct_test": float((test[col] <= 0.10).mean()),
            "share_q_le_5pct_test_tonnage_weighted": float(w[test[col] <= 0.05].sum() / w.sum()),
            "share_q_le_10pct_test_tonnage_weighted": float(w[test[col] <= 0.10].sum() / w.sum())}


def brazzaville_at(e, bz_inputs):
    totals, markets, products = bz_load(bz_inputs)
    n = len(markets); out = {}; max_gap = 0.0
    for design in DESIGNS:
        worst, robust = [], Counter()
        for p in products:
            train = np.array([totals["Rainy", p, m] for m in markets])
            dry = np.array([totals["Dry", p, m] for m in markets])
            if train.sum() <= 0 or dry.sum() <= 0:
                continue
            ref = dry / dry.sum()
            _, groups = arrangement(markets, train, design)
            widths, statuses = [], {t: [] for t in BZ_THRESHOLDS}
            for lost in [None] + list(range(len(groups))):
                lo, hi = closed_form(ref, groups, lost, e)
                if lost in (None, 0):
                    llo, lhi = lp(ref, groups, lost, e)
                    max_gap = max(max_gap, float(np.abs(lo - llo).max()), float(np.abs(hi - lhi).max()))
                widths.append(float(np.mean(hi - lo)))
                for t in BZ_THRESHOLDS:
                    statuses[t].append([status(lo[j], hi[j], t) for j in range(n)])
            worst.append(max(widths[1:]))
            for t in BZ_THRESHOLDS:
                for j in range(n):
                    u = {s[j] for s in statuses[t]}
                    robust[t] += len(u) == 1 and "unresolved" not in u
        out[design] = {"worst_single_loss_mean_width_median": statistics.median(worst),
                       "robust_resolved": {f"{int(100 * t)}pct": robust[t] for t in BZ_THRESHOLDS}}
    assert max_gap < 1e-8, max_gap
    return out, max_gap


def run(output_dir, inputs_dir, recorded_dir=None):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    P = load_pairs(inputs_dir)
    sets = {"all_items": P, "staples": P[P.Item.isin(STAPLES)],
            "staples_X_ge_1000t": P[P.Item.isin(STAPLES) & (P.X >= 1000)]}
    res = {}
    for name, S in sets.items():
        res[name] = {"exporter_record_as_report": summarise(S, "q", "X"),
                     "importer_record_as_report": summarise(S, "q_rev", "M"),
                     "country_pairs": int(S.groupby(["E", "I"]).ngroups), "items": int(S.Item.nunique())}
        r = res[name]["exporter_record_as_report"]
        print(f"V4 {name}: {r['calibration_pairs']} cal / {r['test_pairs']} test pairs; e90 {r['e90'] * 100:.1f}%; "
              f"test coverage {r['test_coverage'] * 100:.2f}% (tonnage {r['test_coverage_tonnage_weighted'] * 100:.2f}%); "
              f"median q {r['median_q_test'] * 100:.1f}%; within 5% {r['share_q_le_5pct_test'] * 100:.1f}%, "
              f"within 10% {r['share_q_le_10pct_test'] * 100:.1f}% (tonnage {r['share_q_le_10pct_test_tonnage_weighted'] * 100:.1f}%)", flush=True)
    e_st = res["staples"]["exporter_record_as_report"]["e90"]
    if e_st < 1:
        bz, gap = brazzaville_at(e_st, HERE.parent / "inputs" / "brazzaville")
        link = {"e": e_st, "results": bz, "max_lp_closed_form_gap": gap}
        print(f"V4 Brazzaville at e = {e_st * 100:.1f}%: " + "; ".join(
            f"{d}: width {v['worst_single_loss_mean_width_median'] * 100:.2f}%, robust {'/'.join(str(x) for x in v['robust_resolved'].values())}"
            for d, v in bz.items()), flush=True)
    else:
        link = {"e": e_st, "results": None,
                "note": "Staple e90 >= 1: a report then bounds nothing from below, so the Brazzaville re-run is not informative and was not made (protocol condition)."}
        print(f"V4 staple e90 = {e_st * 100:.1f}% >= 100%: Brazzaville re-run not made (protocol condition)", flush=True)
    result = {"title": "Recording precision from FAOSTAT mirror records (protocol V4)",
              "protocol": "validation_protocol/VALIDATION_PROTOCOL.txt v1.0.0",
              "protocol_sha256": json.loads(LOCK.read_text(encoding="utf-8"))["protocol_sha256"],
              "calibration_years": [CAL_YEARS[0], CAL_YEARS[-1]], "test_years": [TEST_YEARS[0], TEST_YEARS[-1]],
              "pairs": "both records positive and flagged A (official)", "staples": list(STAPLES),
              "deviations_from_protocol": [], "results": res, "brazzaville_at_staple_e90": link,
              "interpretation": "q measures disagreement between two official records (timing, transit, re-export and recording), not error against physical flows."}
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--inputs", type=Path, default=root / "inputs" / "validation")
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "african_reporting")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, a.inputs, a.recorded)
