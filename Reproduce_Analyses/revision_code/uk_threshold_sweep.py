"""UK decision-threshold sweep for the Array revision (Reviewer 1, point 7).

Reads the recorded UK intervals (recorded_results/decision/INTERVALS.csv) and
classifies every total-variation interval with a positive group total against
thresholds from 1% to 80% of the group total in 1% steps. A classification is
incorrect when the interval says above (below) but the recorded truth is below
(above). The four submitted thresholds (5, 10, 25, 50%) are checked against
recorded_results/decision/RESULTS.json.

This reclassifies recorded intervals; it does not re-derive them.
"""
from pathlib import Path
import argparse, csv, json, sys

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE.parent / "code"))

GRID = [i / 100 for i in range(1, 81)]


def classify(lower, upper, threshold, tol=1e-8):
    if lower >= threshold - tol:
        return "above"
    if upper < threshold - tol:
        return "below"
    return "unresolved"


def run(output_dir, inputs_dir, recorded_dir):
    out = Path(output_dir); out.mkdir(parents=True, exist_ok=True)
    recorded = Path(recorded_dir)
    with (recorded / "INTERVALS.csv").open(newline="", encoding="utf-8") as fh:
        sel = [(float(r["lower"]), float(r["upper"]), float(r["truth"]), float(r["group_total"]))
               for r in csv.DictReader(fh) if r["method"] == "temflow_tv" and float(r["group_total"]) > 0]
    sweep = []
    for frac in GRID:
        resolved = above = below = wrong = 0
        for lo, hi, truth, total in sel:
            thr = frac * total
            state = classify(lo, hi, thr)
            if state == "unresolved":
                continue
            resolved += 1; above += state == "above"; below += state == "below"
            wrong += state != classify(truth, truth, thr)
        sweep.append({"threshold": frac, "resolved": resolved, "resolved_fraction": resolved / len(sel),
                      "above": above, "below": below, "wrong": wrong})

    rec = {(d["threshold"]): d for d in json.loads((recorded / "RESULTS.json").read_text(encoding="utf-8"))["decisions"]
           if d["method"] == "temflow_tv" and d["selection"] == "all"}
    for t, d in rec.items():
        s = next(s for s in sweep if abs(s["threshold"] - t) < 1e-12)
        assert (s["resolved"], s["above"], s["wrong"]) == (d["resolved"], d["above"], d["wrong"]) and d["cases"] == len(sel), t

    low = min(sweep, key=lambda s: (s["resolved_fraction"], s["threshold"]))
    pick = lambda t: next(s for s in sweep if abs(s["threshold"] - t) < 1e-12)
    summary = {"compartments": len(sel),
               "minimum_resolved_fraction": low["resolved_fraction"], "minimum_at_threshold": low["threshold"],
               "wrong_range": [min(s["wrong"] for s in sweep), max(s["wrong"] for s in sweep)],
               "resolved_fraction_at_50pct": pick(0.5)["resolved_fraction"],
               "resolved_fraction_at_80pct": pick(0.8)["resolved_fraction"]}
    print(f"UK sweep: minimum resolved {summary['minimum_resolved_fraction'] * 100:.2f}% at {low['threshold']:.0%}; "
          f"wrong {summary['wrong_range'][0]}-{summary['wrong_range'][1]}; "
          f"{summary['resolved_fraction_at_50pct'] * 100:.2f}% at 50%, {summary['resolved_fraction_at_80pct'] * 100:.2f}% at 80%",
          flush=True)
    result = {"title": "UK total-variation intervals: threshold sweep 1-80%",
              "selection": "temflow_tv intervals with positive group total, recorded_results/decision/INTERVALS.csv",
              "threshold_rule": "Threshold is a fraction of the group total; at least = above, as in decision_analysis.py",
              "submitted_thresholds_match_recorded_decisions": True,
              "summary": summary}
    (out / "RESULTS.json").write_text(json.dumps(result, indent=2) + "\n", encoding="utf-8")
    with (out / "sweep.csv").open("w", newline="", encoding="utf-8") as fh:
        w = csv.DictWriter(fh, fieldnames=list(sweep[0])); w.writeheader(); w.writerows(sweep)
    return result


if __name__ == "__main__":
    root = HERE.parent
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--recorded", type=Path, default=root / "recorded_results" / "decision")
    ap.add_argument("--output", type=Path, required=True)
    a = ap.parse_args()
    run(a.output, None, a.recorded)
