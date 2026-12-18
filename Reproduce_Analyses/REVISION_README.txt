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

These are retrospective scenario evaluations on derived survey quantities, not
independent field validation.
