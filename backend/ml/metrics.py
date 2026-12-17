"""Average views before counting outcomes. Abstentions stay out of matched comparisons."""
import numpy as np
from .sequence import D, F, DRILLS, FAULTS, SCALE, MOVEMENT


def calibration(conf, truth):
    bins = []
    for i in range(10):
        mask = np.minimum((conf * 10).astype(int), 9) == i
        if mask.any():
            bins.append(dict(bin=i, n=int(mask.sum()), confidence=float(conf[mask].mean()),
                             observed=float(truth[mask].mean())))
    return dict(reliability=bins, ece=sum(b["n"] * abs(b["confidence"]-b["observed"]) for b in bins)
                / len(conf) if len(conf) else None)


def binary(truth, p):
    ok = np.isfinite(truth) & np.isfinite(p)
    y, prob = truth[ok], p[ok]
    if not len(y):
        return dict(n=0)
    yes = prob >= .5
    tp = int(sum(yes & (y == 1)))
    return dict(n=len(y), positives=int(sum(y)), accuracy=float((yes == y).mean()),
                precision=tp/max(1, int(sum(yes))), recall=tp/max(1, int(sum(y))),
                f1=2*tp/max(1, int(sum(yes)+sum(y))), **calibration(prob, y))


def measure(groups, predictions):
    sizes = [len(g["views"]) for g in groups]
    p = np.stack([x.mean(0) for x in np.split(predictions, np.cumsum(sizes)[:-1])])
    y = np.stack([g["y"] for g in groups])
    actual = y[:, :D].argmax(1)
    found = p[:, :D].argmax(1)
    known = np.isfinite(p[:, :D]).all(1)
    matrix = np.zeros((D, D), int)
    np.add.at(matrix, (actual[known], found[known]), 1)
    report = dict(confusion=matrix.tolist(), per_drill={d: float(row[i]/row.sum()) if row.sum() else None
                  for i, (d, row) in enumerate(zip(DRILLS, matrix))},
                  recognition=calibration(p[known, :D].max(1), (actual == found)[known]),
                  movement_mae={}, review=[])
    for j, name in enumerate(["correct", *FAULTS], D):
        rules = np.array([g["rule"].get(name, np.nan) for g in groups])
        report[name] = dict(rule_observations=int(np.isfinite(rules).sum()),
                            rule_flags=int(np.nansum(rules)), model=binary(y[:, j], p[:, j]), rules=binary(y[:, j], rules),
                            matched=binary(y[:, j], np.where(np.isfinite(rules), p[:, j], np.nan)))
    for j, key in enumerate(MOVEMENT):
        error = abs(y[:, j-3] - p[:, j-3]) * SCALE[j]
        report["movement_mae"][key] = float(np.nanmean(error)) if np.isfinite(error).any() else None
    for g, row in zip(groups, p):
        if row[:D].argmax() != g["y"][:D].argmax() or row[:D].max() < .85 or any(np.isfinite(row[j]) and
                (max(row[j], 1-row[j]) < .85 or (key in g["rule"] and (row[j] >= .5) != g["rule"][key]))
                for j, key in enumerate(["correct", *FAULTS], D)):
            report["review"].append(g["key"])
    return report
