"""Repeat the Array revision sensitivity analyses and compare with recorded results.

Companion to repeat_analyses.py, which repeats the original submission's
analyses and is unchanged. This script

  1. checks the SHA-256 of every file listed in REVISION_MANIFEST.json
     (revision code, recorded revision results, and the inputs they read);
  2. reruns each revision analysis into a new output folder;
  3. compares every saved number with the recorded result
     (absolute tolerance 1e-7, relative tolerance 1e-9).

Usage:  python Reproduce_Analyses/repeat_revision_analyses.py --output NEW_FOLDER
        python Reproduce_Analyses/repeat_revision_analyses.py --record   (maintainers only)
"""
from pathlib import Path
from datetime import datetime
import argparse, csv, hashlib, json, math, runpy, shutil, sys, traceback

HERE = Path(__file__).resolve().parent
CODE = HERE / "revision_code"
RECORDED = HERE / "revision_results"
MANIFEST = HERE / "REVISION_MANIFEST.json"

# name -> (script, inputs folder, recorded original-submission folder it cross-checks)
ANALYSES = {
    "uk_alternative_partitions": ("uk_alternative_partitions.py", "inputs", "recorded_results/decision"),
    "brazzaville_conversion_perturbation": ("brazzaville_conversion_perturbation.py", "inputs/brazzaville",
                                            "recorded_results/african_reporting"),
    "brazzaville_aggregation_sweep": ("brazzaville_aggregation_sweep.py", "inputs/brazzaville",
                                      "recorded_results/african_reporting"),
    "uk_threshold_sweep": ("uk_threshold_sweep.py", "inputs", "recorded_results/decision"),
    "brazzaville_total_error": ("brazzaville_total_error.py", "inputs/brazzaville",
                                "recorded_results/african_reporting"),
    "uk_joint_calibration": ("uk_joint_calibration.py", "inputs", "recorded_results/decision"),
    "brazzaville_report_error": ("brazzaville_report_error.py", "inputs/brazzaville",
                                 "recorded_results/african_reporting"),
    "brazzaville_breakdown_votes": ("brazzaville_breakdown_votes.py", "inputs/brazzaville",
                                    "recorded_results/african_reporting"),
    # External-data validation (validation_protocol/VALIDATION_PROTOCOL.txt, locked before this code).
    "validation_fewsnet": ("validation_fewsnet.py", "inputs/validation", "recorded_results/decision"),
    "validation_faostat_mirror": ("validation_faostat_mirror.py", "inputs/validation",
                                  "recorded_results/african_reporting"),
    # Post-hoc sensitivity analyses of the validation (specified after its results were known).
    "validation_sensitivity": ("validation_sensitivity.py", "inputs/validation", "recorded_results/decision"),
    # Real-gap replay (validation_protocol/REAL_GAP_PROTOCOL.txt, locked before this code).
    "validation_real_gaps": ("validation_real_gaps.py", "inputs/validation", "recorded_results/decision"),
}
# The kernel check lives with the source (tools/revision_checks) and reads src/temflow.
LP_CHECK = "independent_lp_check"
LP_TREES = 300
TRACKED_INPUTS = ["inputs/cattle-movements-to-slaughterhouses-during-2010.csv",
                  "inputs/validation/fewsnet_uganda_xbt.csv.gz", "inputs/validation/fewsnet_malawi_xbt.csv.gz",
                  "inputs/validation/fewsnet_tanzania_xbt.json.gz",
                  "inputs/validation/faostat_dtm_africa_intra_quantity.csv.gz",
                  "inputs/validation/ATTRIBUTION_AND_LICENCE.txt",
                  "validation_protocol/VALIDATION_PROTOCOL.txt", "validation_protocol/VALIDATION_PROTOCOL_LOCK.json",
                  "validation_protocol/REAL_GAP_PROTOCOL.txt", "validation_protocol/REAL_GAP_PROTOCOL_LOCK.json",
                  "inputs/brazzaville/dt_produce_flows_retail_market.csv",
                  "code/african_reporting.py", "code/production_compositional.py", "code/production_tree.py",
                  "recorded_results/decision/RESULTS.json",
                  "recorded_results/african_reporting/RESULTS.json",
                  "recorded_results/african_reporting/product_thresholds.csv",
                  "recorded_results/african_reporting/threshold_summary.csv",
                  "recorded_results/decision/INTERVALS.csv"]


def sha(p):
    return hashlib.sha256(Path(p).read_bytes()).hexdigest()


def equal(a, b, path="result"):
    if isinstance(a, dict):
        assert a.keys() == b.keys(), path + " keys"
        for k in a:
            equal(a[k], b[k], path + "/" + str(k))
    elif isinstance(a, list):
        assert len(a) == len(b), path + " length"
        for i, (x, y) in enumerate(zip(a, b)):
            equal(x, y, path + "/" + str(i))
    elif isinstance(a, (float, int)) and not isinstance(a, bool):
        assert math.isclose(a, b, rel_tol=1e-9, abs_tol=1e-7), (path, a, b)
    else:
        assert a == b, (path, a, b)


def compare_csv(left, right, name):
    with open(left, newline="", encoding="utf-8") as f:
        a = list(csv.DictReader(f))
    with open(right, newline="", encoding="utf-8") as f:
        b = list(csv.DictReader(f))
    assert len(a) == len(b), name + " rows"
    for i, (x, y) in enumerate(zip(a, b)):
        assert x.keys() == y.keys(), name + " columns"
        for k in x:
            try:
                equal(float(x[k]), float(y[k]), f"{name}/{i}/{k}")
            except ValueError:
                assert x[k] == y[k], (name, i, k)


def run_lp_check(target, source_root=None):
    sys.path.insert(0, str(HERE / "code"))
    from source_location import locate_source
    source = locate_source(HERE, source_root)
    module = runpy.run_path(str(source / "tools" / "revision_checks" / "independent_lp_check.py"),
                            run_name="revision_analysis")
    result = module["run"](source / "src", LP_TREES, Path(target) / "RESULTS.json")
    assert result["pass"], "independent LP check failed"


def run_one(name, target):
    script, inputs, recorded = ANALYSES[name]
    module = runpy.run_path(str(CODE / script), run_name="revision_analysis")
    module["run"](target, HERE / inputs, HERE / recorded)


def tracked_files():
    files = [HERE / "REVISION_README.txt", Path(__file__).resolve()]
    files += [p for p in sorted(CODE.glob("*.py"))]
    files += [p for p in sorted(RECORDED.rglob("*")) if p.is_file()]
    files += [HERE / rel for rel in TRACKED_INPUTS]
    return files


def record():
    for name in ANALYSES:
        target = RECORDED / name
        if target.exists():
            shutil.rmtree(target)
        print("Recording", name, flush=True)
        run_one(name, target)
    if (RECORDED / LP_CHECK).exists():
        shutil.rmtree(RECORDED / LP_CHECK)
    print("Recording", LP_CHECK, flush=True)
    run_lp_check(RECORDED / LP_CHECK)
    files = {p.relative_to(HERE).as_posix(): sha(p) for p in tracked_files()}
    MANIFEST.write_text(json.dumps({"scope": "Array revision analyses: code, recorded results and the inputs they read.",
                                    "files": files}, indent=2) + "\n", encoding="utf-8")
    print("Wrote", MANIFEST.name, "with", len(files), "entries")


def main():
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--output", type=Path)
    ap.add_argument("--record", action="store_true", help="Rewrite recorded revision results (maintainers only).")
    ap.add_argument("--source-root", type=Path, help="Source folder containing src/temflow and tools/revision_checks.")
    args = ap.parse_args()
    if args.record:
        record(); return 0
    out = (args.output or HERE / "fresh_runs" / ("revision-" + datetime.now().strftime("%Y%m%d-%H%M%S-%f"))).resolve()
    if out.exists():
        raise ValueError("Choose a new output folder; recorded or previous results will not be overwritten.")
    out.mkdir(parents=True)
    report = {"status": "running", "checks": {}, "fresh_output": str(out), "python": sys.version}
    try:
        manifest = json.loads(MANIFEST.read_text(encoding="utf-8"))
        for rel, digest in manifest["files"].items():
            assert sha(HERE / rel) == digest, "Checksum mismatch: " + rel
        report["checks"]["revision_integrity"] = {"status": "pass", "files": len(manifest["files"])}
        for name in ANALYSES:
            print("Running", name.replace("_", " "), "...", flush=True)
            run_one(name, out / name)
            equal(json.loads((RECORDED / name / "RESULTS.json").read_text(encoding="utf-8")),
                  json.loads((out / name / "RESULTS.json").read_text(encoding="utf-8")), name)
            for p in sorted((RECORDED / name).glob("*.csv")):
                compare_csv(p, out / name / p.name, f"{name}/{p.name}")
            report["checks"][name] = {"status": "pass"}
        print("Running independent LP check of the structural kernel ...", flush=True)
        run_lp_check(out / LP_CHECK, args.source_root)
        equal(json.loads((RECORDED / LP_CHECK / "RESULTS.json").read_text(encoding="utf-8")),
              json.loads((out / LP_CHECK / "RESULTS.json").read_text(encoding="utf-8")), LP_CHECK)
        report["checks"][LP_CHECK] = {"status": "pass", "trees": LP_TREES}
        report["status"] = "pass"
    except Exception as exc:
        report["status"] = "fail"; report["error"] = str(exc)
        (out / "ERROR.txt").write_text(traceback.format_exc(), encoding="utf-8")
    (out / "REPORT.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(report["status"].upper() + ": " + str(out / "REPORT.json"), flush=True)
    return 0 if report["status"] == "pass" else 1


if __name__ == "__main__":
    raise SystemExit(main())
