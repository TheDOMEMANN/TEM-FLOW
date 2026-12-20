"""Figures 2 and 3 of the revised Array manuscript, drawn from recorded results.

Figure 2  UK threshold sweep, 1-80% of the movement-group total, for the three
          interval methods, computed from recorded_results/decision/INTERVALS.csv.
          The four Table 2 thresholds are checked against the recorded decisions.
Figure 3  Brazzaville report-loss resilience: (A) worst-loss width per vegetable
          under individual reports, with the paired value 2/14; (B) median
          worst-loss width against the number of report groups.

Output: vector PDF and EPS, and 1200-dpi PNG and TIFF, at final print size
(Figure 2: one column, 90 mm; Figure 3: full width, 190 mm), 8-pt type,
Okabe-Ito colour-blind-safe palette.

Usage: python make_revision_figures.py --output FOLDER
"""
from pathlib import Path
import argparse, csv, json

import matplotlib
matplotlib.use("Agg")
import matplotlib.pyplot as plt

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
MM = 1 / 25.4
OKABE = {"black": "#000000", "orange": "#E69F00", "sky": "#56B4E9", "green": "#009E73",
         "blue": "#0072B2", "vermillion": "#D55E00", "purple": "#CC79A7", "grey": "#7F7F7F"}
plt.rcParams.update({
    "font.family": "DejaVu Sans", "font.size": 8, "axes.labelsize": 8, "axes.titlesize": 8,
    "xtick.labelsize": 7.5, "ytick.labelsize": 7.5, "legend.fontsize": 7.5,
    "axes.linewidth": 0.6, "xtick.major.width": 0.6, "ytick.major.width": 0.6,
    "xtick.major.size": 2.5, "ytick.major.size": 2.5, "lines.linewidth": 1.1,
    "pdf.fonttype": 42, "ps.fonttype": 42, "svg.fonttype": "none",
    "axes.spines.top": False, "axes.spines.right": False,
})


def save(fig, out, name):
    for ext, kw in (("pdf", {}), ("eps", {}), ("png", {"dpi": 1200}), ("tiff", {"dpi": 1200, "pil_kwargs": {"compression": "tiff_lzw"}})):
        fig.savefig(out / f"{name}.{ext}", facecolor="white", **kw)
    plt.close(fig)


def classify(lo, hi, thr, tol=1e-8):
    return "above" if lo >= thr - tol else ("below" if hi < thr - tol else "unresolved")


def figure_2(out):
    methods = [("information_only", "Information only", OKABE["grey"], (0, (1.2, 1.2))),
               ("temflow_tv", "Total variation (TEM-FLOW)", OKABE["blue"], "-"),
               ("calibrated_box", "Calibrated box", OKABE["vermillion"], (0, (4, 1.5)))]
    rows = {m: [] for m, *_ in methods}
    with (ROOT / "recorded_results/decision/INTERVALS.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            if float(r["group_total"]) > 0 and r["method"] in rows:
                rows[r["method"]].append((float(r["lower"]), float(r["upper"]), float(r["truth"]), float(r["group_total"])))
    grid = [i / 100 for i in range(1, 81)]
    sweep = {}
    for m in rows:
        res, wrong = [], []
        for t in grid:
            n = w = 0
            for lo, hi, truth, total in rows[m]:
                s = classify(lo, hi, t * total)
                if s != "unresolved":
                    n += 1; w += s != classify(truth, truth, t * total)
            res.append(n); wrong.append(w)
        sweep[m] = (res, wrong)
    recorded = json.loads((ROOT / "recorded_results/decision/RESULTS.json").read_text(encoding="utf-8"))["decisions"]
    for d in recorded:
        if d["selection"] == "all" and d["method"] in sweep:
            i = grid.index(d["threshold"])
            assert (sweep[d["method"]][0][i], sweep[d["method"]][1][i]) == (d["resolved"], d["wrong"]), d
            assert len(rows[d["method"]]) == d["cases"] == 9859
    x = [100 * t for t in grid]
    fig, (a, b) = plt.subplots(2, 1, figsize=(90 * MM, 112 * MM), sharex=True, layout="constrained")
    for m, label, color, ls in methods:
        res, wrong = sweep[m]
        a.plot(x, [100 * n / 9859 for n in res], color=color, ls=ls, label=label)
        b.plot([xi for xi, n in zip(x, res) if n], [100 * w / n for w, n in zip(wrong, res) if n], color=color, ls=ls)
    for ax in (a, b):
        for t in (5, 10, 25, 50):
            ax.axvline(t, color="#9a9a9a", lw=0.5, ls=":", zorder=0)
    a.set(ylabel="Questions resolved (%)", ylim=(0, 102))
    b.set(ylabel="Incorrect among resolved (%)", xlabel="Threshold (% of movement-group total)", xlim=(0, 81), ylim=(0, None))
    b.set_xticks([0, 5, 10, 25, 50, 80])
    b.legend(*a.get_legend_handles_labels(), loc="upper right", frameon=False, handlelength=2.6)
    for ax, letter in ((a, "A"), (b, "B")):
        ax.text(-0.16, 1.0, letter, transform=ax.transAxes, fontweight="bold", fontsize=9, va="bottom")
    save(fig, out, "Figure_2")
    return {m: {"resolved": sweep[m][0], "wrong": sweep[m][1]} for m in sweep}


def figure_3(out):
    rows = []
    with (ROOT / "recorded_results/african_reporting/product_outcomes.csv").open(newline="", encoding="utf-8") as fh:
        for r in csv.DictReader(fh):
            rows.append(r)
    ind = sorted(((float(r["worst_single_loss_mean_width_share"]) * 100, r["product"]) for r in rows
                  if r["design"] == "seven_individual_markets"))
    paired = {float(r["worst_single_loss_mean_width_share"]) for r in rows if r["design"] == "seven_paired_market_groups"}
    assert len(ind) == 16 and max(abs(p - 2 / 14) for p in paired) < 1e-12
    agg = json.loads((ROOT / "revision_results/brazzaville_aggregation_sweep/RESULTS.json").read_text(encoding="utf-8"))
    sweep = [e for e in agg["sweep"] if e["rule"] == "consecutive"]

    fig, (a, b) = plt.subplots(1, 2, figsize=(190 * MM, 80 * MM), layout="constrained",
                               gridspec_kw={"width_ratios": [1.15, 1]})
    y = range(len(ind))
    a.axvline(100 * 2 / 14, color=OKABE["vermillion"], lw=1.1, ls="--", label="Paired reports, all vegetables (14.29%)")
    a.scatter([v for v, _ in ind], y, s=16, color=OKABE["blue"], zorder=3, label="Individual reports")
    a.set_yticks(list(y)); a.set_yticklabels([p for _, p in ind])
    a.set(xlabel="Worst-loss mean width (% of sample total)", xlim=(0, 50))
    a.tick_params(axis="y", length=0)
    a.grid(axis="y", color="#e6e6e6", lw=0.5); a.set_axisbelow(True)
    a.legend(loc="lower center", bbox_to_anchor=(0.5, 1.0), ncol=2, frameon=False, columnspacing=1.5)

    k = [e["reports"] for e in sweep]
    med = [e["worst_single_loss_mean_width_median_pct"] for e in sweep]
    lo = [m - e["worst_single_loss_mean_width_range_pct"][0] for m, e in zip(med, sweep)]
    hi = [e["worst_single_loss_mean_width_range_pct"][1] - m for m, e in zip(med, sweep)]
    pos = list(range(len(k)))
    b.errorbar(pos, med, yerr=[lo, hi], color=OKABE["blue"], marker="o", ms=4, capsize=2.5, lw=1.1, elinewidth=0.8)
    for p, m in zip(pos, med):
        b.annotate(f"{m:.2f}%".replace(".00%", "%"), (p, m), textcoords="offset points", xytext=(5, 4), fontsize=7)
    b.set_xticks(pos); b.set_xticklabels([str(v) for v in k])
    b.set(xlabel="Number of report groups\n(14 markets, sample total retained)", ylabel="Median worst-loss mean width (%)",
          ylim=(-3, 108), xlim=(-0.4, len(k) - 0.4))
    for ax, letter in ((a, "A"), (b, "B")):
        ax.text(-0.02 if ax is b else -0.30, 1.0 if ax is b else 1.08, letter, transform=ax.transAxes, fontweight="bold", fontsize=9,
                va="bottom", ha="right" if ax is b else "left")
    save(fig, out, "Figure_3")
    return {"individual_by_vegetable_pct": ind, "aggregation_median_pct": dict(zip(k, med))}


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", type=Path, default=ROOT / "revision_figures")
    a = ap.parse_args()
    a.output.mkdir(parents=True, exist_ok=True)
    f2 = figure_2(a.output); f3 = figure_3(a.output)
    (a.output / "FIGURE_DATA.json").write_text(json.dumps({"figure_2": f2, "figure_3": f3}, indent=1) + "\n", encoding="utf-8")
    print("Wrote Figure_2 and Figure_3 to", a.output)
