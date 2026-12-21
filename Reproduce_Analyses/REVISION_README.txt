ARRAY REVISION SENSITIVITY ANALYSES — DECEMBER 2026
Software version: TEM-FLOW 1.0.0. Manuscript ARRAY-D-26-06723, major revision.

The structural kernel is unchanged. repeat_analyses.py, README.txt,
MANIFEST.json and every file under recorded_results are byte-identical to the
5 October 2026 revision; the revision analyses have their own runner.

RUN
From this folder, with the requirements of README.txt installed:
  python repeat_revision_analyses.py --output "PATH_TO_NEW_OUTPUT"
The runner checks every SHA-256 in REVISION_MANIFEST.json, reruns each
analysis in revision_code into the new folder, and compares every saved number
with revision_results (absolute tolerance 1e-7, relative tolerance 1e-9).
REPORT.json in the output folder records each check.

ANALYSES
uk_alternative_partitions
  UK 2010 cattle movements, total-variation intervals as in
  decision_analysis.py, under three month partitions:
    original       fit Jan-May, calibrate Jun-Aug, test Sep-Dec (submitted)
    shifted_early  fit Jan-Apr, calibrate May-Aug, test Sep-Dec
    shifted_late   fit Feb-Jun, calibrate Jul-Sep, test Oct-Dec
  The submitted split is checked against recorded_results/decision, and every
  test interval against the production compositional kernel.

brazzaville_conversion_perturbation
  Independent multiplicative error on each (product, market) volume, uniform
  on [1-s, 1+s] for s = 10% and 20%, shared by both seasons; 200 draws per
  level; numpy default_rng, seed 0. Designs and bounds are imported from
  code/african_reporting.py; the unperturbed case is checked against Table 3.
  The paired width stays at 2/14 by accounting alone. The retail file has no
  sampling-weight column (its columns are listed in RESULTS.json).

brazzaville_aggregation_sweep
  The 14 markets in 1, 2, 3, 4, 7 or 14 disjoint reports, archived total
  retained, every single-report loss. Bounds in closed form, each checked by
  linear programming. A lost group total is recovered from the total; a market
  alone in its group is fixed at its value, so 14 reports give zero width.
  Robust decisions (the same resolved status under no loss and every single
  loss) are reported at 5, 10, 25 and 50%.
  Markets are ranked by Rainy-season volume (largest first, ties by name).
    consecutive  ranked list cut into k consecutive blocks, sizes differing by
                 at most one, larger blocks first (k=3: 5/5/4; k=4: 4/4/3/3)
    folded       ranked markets dealt to groups 1..k, then k..1, and so on;
                 k=7 equals the submitted paired design and its robust
                 decisions are checked against Table 3.
  An earlier local version gave a single-market group the range [0, value];
  it reported 7.14% for 14 reports. The correct width is 0%.

uk_threshold_sweep
  Reclassifies the recorded UK total-variation intervals
  (recorded_results/decision/INTERVALS.csv, positive group totals) at
  thresholds of 1-80% of the group total. The 5, 10, 25 and 50% points are
  checked against the recorded decisions.

brazzaville_total_error
  The archived total may be off by +/-delta (0, 5%, 10%) while the retained
  reports stay exact. Bounds by linear programming, each checked against a
  closed form; widths and robust decisions for both designs. delta = 0
  reproduces Table 2 and Table 3 exactly.

uk_joint_calibration
  Repeats the original UK split with the total-variation calibration level
  raised from 90% to 92.5, 95, 97.5 and 99%, and reports full-set coverage,
  positive-flow coverage, median width and resolution at 5/10/25/50%. The 90%
  level reproduces the recorded decision results. A test-scaled reference
  (the smallest common radius scaling giving 90% full-set coverage in the test
  months) is reported descriptively; it uses test outcomes and is not a rule.

brazzaville_report_error
  Each retained report may be off by +/-e of its value (0, 5%, 10%) while the
  archived total stays exact. Bounds by linear programming, each checked
  against a closed form; widths and robust decisions for both designs. e = 0
  reproduces Table 2 and Table 3 exactly.

brazzaville_breakdown_votes
  Checks the Supplementary Methods proposition that each threshold conclusion
  is a weighted vote over the reports: closed-form bounds against LP, the
  supporting report sets against full enumeration of all 128 surviving sets,
  the greedy breakdown number, and the paired precision condition
  e < (t - r)/(1 - r), for e = 0, 5, 10%. e = 0 reproduces the recorded
  robust-decision counts.

EXTERNAL-DATA VALIDATION (protocol locked before analysis)
validation_protocol/VALIDATION_PROTOCOL.txt (v1.0.0) and its SHA-256 lock were
committed on 20 December 2026, before the code below existed and before any
outcome was computed. Inputs (CC BY) are in inputs/validation; see
ATTRIBUTION_AND_LICENCE.txt there.

validation_fewsnet  (protocol V1-V3)
  FEWS NET cross-border trade records for flows involving Uganda, Malawi and
  Tanzania. V1: total-variation intervals as in decision_analysis.py for
  (direction, focal country, product) groups; fit 2019-2021, calibrate 2022,
  test January 2023 - February 2025; three coverage measures and decisions at
  5/10/25/50% fixed in advance. V2: monthly count of monitored crossings with
  no record. V3: what the 2025 monitoring cut left for Uganda's exports.

validation_faostat_mirror  (protocol V4)
  FAOSTAT intra-African trade quantities, 2005-2023: the exporter's and the
  importer's official records of the same flow. Relative disagreement q =
  |M/X - 1|; allowance e90 calibrated on 2005-2016 and its coverage tested on
  2017-2023. faostat_extract_africa.py rebuilds the shipped subset from the
  FAOSTAT bulk file.

validation_sensitivity (revision_code/validation_sensitivity.py)
  Post-hoc checks of the FEWS NET validation, specified after its results were
  known (not in the protocol): coverage by number of fit-period partners;
  cluster-bootstrap intervals over groups; a consistent missing-data rule
  (explicit "No Data" for the product excludes the month); two alternative
  time splits, one fitted after the late-2022 network change; record loss
  counted only when a crossing published nothing.

validation_real_gaps (revision_code/validation_real_gaps.py)
  Real-gap replay under validation_protocol/REAL_GAP_PROTOCOL.txt, whose lock
  was committed before this code. Real patterns of silent crossings are
  imposed on complete months; TEM-FLOW bounds (lost mass carried as unnamed)
  are compared with the truth, with treating gaps as zero, and with an exact
  retained total.

independent_lp_check (tools/revision_checks/independent_lp_check.py)
  Compares the structural kernel's prospective widths with a direct
  paired-allocation linear program on 300 random trees (seed fixed), every
  destination and budget 0-2; two deliberately mutated kernels must be
  detected. Run alone with:
    python tools/revision_checks/independent_lp_check.py src 300
  This is a computational check by the author's own code, not an external
  review of the proof.

FIGURES
Figures 2 and 3 of the revised manuscript are drawn from recorded results by
  python revision_code/make_revision_figures.py --output NEW_FOLDER
(requires matplotlib; see requirements-figures.txt). Before drawing, the
script checks the four Table 2 thresholds against recorded_results/decision
and the paired width against 2/14. revision_figures holds the PDF and PNG
versions; the script also writes EPS and 1200-dpi TIFF.

These are retrospective scenario evaluations on derived survey quantities, not
independent field validation.
