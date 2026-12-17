# Local pose model card

## Intended use

Instructor assistance only. The rules produce the official verdict. A model cannot pass a missing check, change the stored score or supply a missing rule measurement. Live advice is separate and ephemeral. Every hint includes the version and an uncalibrated model probability. Below 85% the app stays silent. Only visible checks can receive a second opinion. For a recognised drill without rules, the experimental estimate is an overall classification and requires both training labels for that drill.

## Data and labels

The original 30 demonstrations cover 20 classes and 61 views, with no verified performer split, deliberately faulty controls or measured movement targets. **Far too few for real accuracy.** Smoke runs reuse the training set, are barred from activation and train recognition only. No score from them estimates generalisation. The reference Dayne Mudh cameras are inconsistent. Review the source before using it as labelled data.

New recordings store drill, performer, label, faults, notes, lighting, setting and cameras in take.json. Missing tags on an incorrect example leave its fault targets unknown. A tagged example assumes the tag list is exhaustive for applicable checks. For multiple positions or movement phases supply an optional array in take.json. Times are seconds on the shared clock. Each phase supplies its own labels. Example for a measured right turn:

```json
{"phases":[{"start":1.2,"end":4.5,"label":"incorrect","faults":["turn_right"],"turn_degrees":65}]}
```

Optional independent measurements are step_seconds, pace_cm and signed turn_degrees (positive right). Missing targets are masked. Without phase labels a take is one training example per view. Use one movement per take. Neither automatic phase annotation nor precision measurement from an uncalibrated view is assumed.

## Method

RTMPose balanced Halpe-26 uses the local pose cache. Each view supplies 48 time samples centred on the hips and divided by body height, with joint confidence, duration and camera role. Different camera perspectives remain distinct. The tree baseline uses geometric feature percentiles over thirds of the clip. A small PyTorch temporal CNN shares features between 20-class recognition, overall correctness, multi-label rule faults and three movement regressions. Losses are cross entropy, masked binary cross entropy and masked smooth L1. Augmentation includes rotation, time warp, joint dropout and reflection with anatomical, direction and signed turn swaps. Salutes are excluded from reflection to preserve the required hand.

## Evaluation and release

Run the commands in [README](../README.md). The first non-smoke run freezes approximately one fifth of anonymous codes, at least one, in data/models/holdout.json. At least three codes are needed to run. This technical minimum does not establish adequate coverage. New takes from held performers stay out of training. Changed or missing test fingerprints stop evaluation. Never tune on this test set. Choose parameters using training performers only. Keep paths and codes stable. Hashing includes absolute paths, video content and metadata. Do not rename, relabel or move a frozen take during a comparison.

Each UTC version contains takes.json, network.pt, baseline.joblib and manifest.json with hashes, date, configuration and metrics. Only load local trusted artifacts. Views are averaged per take or annotated phase before counting outcomes. Rows of the confusion matrix are actual drills in manifest order. Per-drill accuracy, per-fault precision, recall, F1 and accuracy, movement mean absolute errors and ten-bin reliability and expected calibration error are reported where targets exist. Missing outcomes have zero support or null metrics. ECE measures calibration and does not correct it. Rule FAIL is positive for fault comparisons. Incomplete or unseen overall verdicts abstain. Review flags are generated on training examples for uncertain or conflicting predictions. These in-sample flags can miss errors.

Settings → Data & system → Choose trained model is the only promotion action. The CNN must beat rule accuracy on the same evaluable correct/incorrect examples with both classes represented, and beat the active CNN on the identical frozen comparison if one exists. The gate checks a single overall metric. It cannot guarantee every fault, drill or movement improves. Inspect support, confusion and reliability before activating. The movement outputs remain research measurements without a validated conversion to a parade-ground score. No production model has been qualified.
