# Dated source revision December 2026 (Array major revision)

Software version remains 1.0.0. The structural kernel is unchanged; scripts for the revision's sensitivity analyses have been added.

- The packaged copy of STRUCTURAL_INPUT_GUIDE.md now matches docs/ ("structural calculation"); the two source-distribution tests pass.
- Reproduce_Analyses/revision_code adds the alternative UK month partitions, the Brazzaville conversion-factor perturbation and the Brazzaville aggregation sweep. Recorded outputs are in revision_results, hashed in REVISION_MANIFEST.json, and repeated by repeat_revision_analyses.py.
- The aggregation sweep fixes a market alone in its group at its value; an earlier local version reported 7.14% instead of 0% for 14 single-market reports.
- Also added: the UK threshold sweep (1-80%), the Brazzaville error-on-total scenario (delta 0, 5, 10%) and tools/revision_checks/independent_lp_check.py, an independent LP check of the kernel's prospective widths on 300 random trees with mutation detection.
- External-data validation: protocol locked before analysis (validation_protocol/), FEWS NET cross-border trade (validation_fewsnet.py: interval test, observed record loss, monitoring cut) and FAOSTAT mirror records (validation_faostat_mirror.py: recording precision), with CC BY inputs in inputs/validation.
- Weighted-vote proposition (Reviewer 1, novelty): brazzaville_breakdown_votes.py checks that each threshold conclusion is a weighted vote over the reports, with greedy breakdown numbers and the paired precision condition.
- Real-gap replay: validation_protocol/REAL_GAP_PROTOCOL.txt (locked before analysis) and validation_real_gaps.py impose real patterns of silent border crossings on complete FEWS NET months. validation_sensitivity.py adds post-hoc checks of the validation (partner count, dependence between months, missing-data rule, alternative splits, crossing-level record loss).
- Reviewer 1 follow-up analyses: uk_joint_calibration.py (calibration level and joint coverage) and brazzaville_report_error.py (error allowances on the reports), both in revision_code with recorded results.
- Figures 2 and 3 of the revised manuscript: revision_code/make_revision_figures.py, outputs in revision_figures.
- repeat_analyses.py and all files under recorded_results are byte-identical to the 5 October 2026 revision.

# Dated source revision 5 October 2026

Software version remains 1.0.0. The Brazzaville retrospective reporting comparison, UK decision comparison and structure-aware timing comparison are supplied with licensed inputs and a portable reproduction runner. Current documentation, public/private data descriptions, map calculation label and release builder are synchronized. Structural mathematics and the original v1.0.0 tag are unchanged.

# Dated source revision 4 October 2026

See SCIENTIFIC_REPORTS_REVISION.txt. Software version remains 1.0.0.

## 1.0.0 — editable source maintenance, 1 October 2026

- Separate source launch, restart, stop and check controls, with a plain-language editing guide.
- Standalone validators load the source next to their scripts when using a borrowed desktop Python runtime.
- Checks write fresh outputs separately and compare them with the saved scientific results.
- Local source/desktop archives now include the structural formulation and revision files; an archive label can distinguish updates without changing 1.0.0.
- The mathematical kernel, observations and geographic route data are unchanged.

# Changelog

## 1.0.0 — structural formulation revision, 1 October 2026

- Integrated sharp prospective uncertainty profiles for nested aggregate records,
  with a known total, bounded errors and an explicit missing-record budget.
- Added general calculations for crossing groups and separate intervals for
  the readings actually entered; incompatible inputs are reported explicitly.
- Added aggregate CSV/JSON input, a desktop calculation panel, CLI and API.
- Added independent linear-program, cut, integer-state and flow-expansion checks.
- Preserved the existing empirical calculations, road geometry and public CPC/OD
  data boundary. No application contaminant values are included.
- Version remains 1.0.0 at the author's request. The original v1.0.0 Git tag is
  unchanged; revision identifiers and file hashes distinguish this extension.


## 1.0.0 — initial release

- Restored predecessor road geometry and made the road cache persist through country selection and Escape.
- Reconciled node coordinates and retained fixed-size map symbols, double-click selection and mouse navigation.
- Added a curator feature dialog for adding nodes and directed routes, reviewing removal of multiple features and connected routes, and restoring removed features by date.
- Added a portable Windows launcher, editable source tree, one version source, checks and release tools.
- Preserved optional model layers, the public/private chemistry boundary and evidence provenance.

Licensed under BSD-3-Clause. Repository and archival identifiers will be added when assigned.
