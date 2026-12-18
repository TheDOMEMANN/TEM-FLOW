"""Brazzaville conversion-factor perturbation for the Array revision (Reviewer 1, point 12).

Retail volume_kg is expenditure divided by an average price per kg, so an error
in that conversion factor scales a market's volume. Each (product, market)
volume is multiplied by an independent factor drawn uniformly from
[1 - s, 1 + s], s = 10% and 20%, shared by the Rainy and Dry seasons for that
product and market. The individual-market and paired designs of the original
analysis are re-evaluated for 200 draws per level, with an explicit seed.

The designs and closed-form bounds are imported unchanged from
african_reporting.py, so the baseline (no perturbation) reproduces Table 3.
The paired width stays at 2/14 by accounting alone.

The retail file carries no survey or sampling-weight column; its columns are
listed in RESULTS.json.
"""
from pathlib import Path
from collections import defaultdict
import argparse, csv, hashlib, json, statistics, sys

import numpy as np

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))
from african_reporting import RAW_NAME, RAW_SHA256, DESIGNS, arrangement, exact_bounds  # noqa: E402

SEED = 0  # seed of the author's original run, so reported values reproduce
DRAWS = 200
LEVELS = (0.10, 0.20)
IND, PAIRED = DESIGNS


def sha256(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def load(inputs):
    raw = Path(inputs) / RAW_NAME
    assert sha256(raw) == RAW_SHA256, "Unexpected Brazzaville source file"
    totals = defaultdict(float)
    markets, products = set(), set()
    with raw.open(encoding="cp1252", newline="") as fh:
        reader = csv.DictReader(fh)
        columns = list(reader.fieldnames)
        for row in reader:
            totals[row["season"], row["type_produit"], row["nom_marche"]] += float(row["volume_kg"])
            markets.add(row["nom_marche"]); products.add(row["type_produit"])
    return totals, sorted(markets), sorted(products), columns


def worst_loss_width(reference, training, markets, design):
    _, groups = arrangement(markets, training, design)
    return max(float(np.mean(np.subtract(*exact_bounds(reference, groups, design, lost)[::-1])))
               for lost in range(7))


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    totals, markets, products, columns = load(inputs_dir)
    base = {}
    for p in products:
        train = np.array([totals["Rainy", p, m] for m in markets])
        dry = np.array([totals["Dry", p, m] for m in markets])
        if train.sum() > 0 and dry.sum() > 0:
            base[p] = (train, dry)

    def medians(factors=None):
        ind, par = [], []
        for i, (p, (train, dry)) in enumerate(base.items()):
            f = np.ones(len(markets)) if factors is None else factors[i]
            tt, dd = train * f, dry * f
            ref = dd / dd.sum()
            ind.append(worst_loss_width(ref, tt, markets, IND))
            par.append(worst_loss_width(ref, tt, markets, PAIRED))
        return statistics.median(ind), statistics.median(par), ind

    b_ind, b_par, b_all = medians()
    recorded = json.loads((Path(recorded_dir) / "RESULTS.json").read_text(encoding="utf-8"))
    rec = {r["design"]: r["worst_single_loss_mean_width_share_median"] for r in recorded["summary"]}
    assert abs(b_ind - rec[IND]) < 1e-12 and abs(b_par - rec[PAIRED]) < 1e-12, "baseline differs from Table 3"
    assert abs(b_par - 2 / 14) < 1e-12

    rng = np.random.default_rng(SEED)
    levels = {}
    for s in LEVELS:
        ind_m, par_m = [], []
        for _ in range(DRAWS):
            factors = 1 + rng.uniform(-s, s, size=(len(base), len(markets)))
            i_med, p_med, _ = medians(factors)
            ind_m.append(i_med); par_m.append(p_med)
        ind_m, par_m = np.array(ind_m), np.array(par_m)
        levels[f"{int(100 * s)}pct"] = {
            "individual_worst_loss_median_of_medians": float(np.median(ind_m)),
            "individual_worst_loss_median_5_95": [float(np.percentile(ind_m, 5)), float(np.percentile(ind_m, 95))],
            "paired_worst_loss_median_min_max": [float(par_m.min()), float(par_m.max())],
            "paired_max_deviation_from_2_over_14": float(np.max(np.abs(par_m - 2 / 14))),
        }
        print(f"+/-{s:.0%}: individual median {np.median(ind_m) * 100:.2f}%  "
              f"(5-95%: {np.percentile(ind_m, 5) * 100:.2f}-{np.percentile(ind_m, 95) * 100:.2f}%), "
              f"paired max deviation from 2/14 {np.max(np.abs(par_m - 2 / 14)):.1e}", flush=True)
        assert np.max(np.abs(par_m - 2 / 14)) < 1e-12

    result = {
        "title": "Brazzaville conversion-factor perturbation",
        "status": "Retrospective scenario evaluation; not independent field validation",
        "raw_sha256": RAW_SHA256, "products": list(base), "markets": markets,
        "perturbation": ("Independent multiplicative factor per (product, market), uniform on [1-s, 1+s], "
                         "shared by Rainy and Dry seasons; designs and bounds from african_reporting.py."),
        "random_generator": "numpy.random.default_rng (PCG64)", "seed": SEED, "draws_per_level": DRAWS,
        "baseline": {"individual_worst_loss_median": b_ind,
                     "individual_worst_loss_range": [min(b_all), max(b_all)],
                     "paired_worst_loss_median": b_par,
                     "matches_recorded_table_3": True},
        "levels": levels,
        "survey_weights": {"retail_file_columns": columns,
                           "weight_column_present": any("poids" in c.lower() or "weight" in c.lower() for c in columns),
                           "note": "The retail file has no sampling-weight column; volumes are unweighted sums of trader records."},
    }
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
