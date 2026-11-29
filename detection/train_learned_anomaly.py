"""Train from normal simulator rows and freeze operating points before final scoring."""
from datetime import datetime, timedelta, timezone
import json

import numpy as np

from detection.detection_engine import WINDOW
from detection.hybrid_detector import detect_anomalies
from detection.learned_anomaly import MODEL_PATH, ROOT, score_values
from detection.sequence_metrics import aggregate, score_sequence
from detection.telemetry_trends import drift_signals
from sensors.machine_simulator import EPISODE_LENGTH, INTERVAL_SECONDS, PROFILES, SENSORS, MachineSimulator

TRAIN = range(700, 740)
SELECT = range(800, 820)
TEST = range(900, 920)


def sequences(asset, seeds):
    for seed in seeds:
        sim = MachineSimulator(asset, seed=seed)
        rows, labels = [], []
        for _ in range(EPISODE_LENGTH):
            values, faults, _ = sim.sample()
            rows.append([values[k] for k in SENSORS])
            labels.append(bool(faults))
        yield np.array(rows), np.array(labels)


def fit(asset):
    normal = np.concatenate([rows[~labels] for rows, labels in sequences(asset, TRAIN)])
    center = np.median(normal, axis=0)
    scale = np.maximum(np.median(abs(normal-center), axis=0) * 1.4826, .01)
    covariance = np.cov(((normal-center)/scale).T)
    precision = np.linalg.inv(.85*covariance + .15*np.diag(np.diag(covariance)))
    params = {"center": center.tolist(), "scale": scale.tolist(), "precision": precision.tolist()}
    held = [score_values(params, rows)[0][~labels] for rows, labels in sequences(asset, SELECT)]
    # Operating point comes from a fixed upper normal validation tail.
    params["threshold"] = float(np.quantile(np.concatenate(held), .99))
    return params


def main():
    model = {"version": "normal-covariance-v1", "features": list(SENSORS),
             "assets": {asset: fit(asset) for asset in PROFILES}}
    results = {key: [] for key in ("learned", "engineering", "combined")}
    start = datetime(2026, 1, 1, tzinfo=timezone.utc)
    times = [start + timedelta(seconds=i*INTERVAL_SECONDS) for i in range(EPISODE_LENGTH)]
    for asset, parameters in model["assets"].items():
        for rows, labels in sequences(asset, TEST):
            learned = score_values(parameters, rows)[0] > parameters["threshold"]
            engineering = []
            for index, row in enumerate(rows):
                tail = rows[max(0,index-WINDOW):index]
                history = {name: tail[:, i].tolist() for i, name in enumerate(SENSORS)}
                engineering.append(bool(detect_anomalies(history, dict(zip(SENSORS, row)))
                                        or drift_signals(rows[max(0,index-17):index+1])))
            engineering = np.array(engineering)
            for label, predicted in (("learned", learned), ("engineering", engineering),
                                     ("combined", learned | engineering)):
                results[label].append(score_sequence(labels, predicted, times))
    report = {
        "dataset": "Five-sensor simulator labels, split by complete seeded episodes",
        "training_seeds": [TRAIN.start, TRAIN.stop-1],
        "threshold_selection_seeds": [SELECT.start, SELECT.stop-1],
        "test_seeds": [TEST.start, TEST.stop-1],
        "operating_point": "99th percentile of normal validation scores, fixed before test",
        "thresholds": {asset: params["threshold"] for asset, params in model["assets"].items()},
        "results": {key: aggregate(rows) for key, rows in results.items()},
        "limitations": ["Simulator-generated fault labels; no externally measured five-channel holdout.",
                        "No scores for unknown asset profiles. Calibration requires representative healthy data."],
    }
    MODEL_PATH.write_text(json.dumps(model, indent=2) + "\n", encoding="utf-8")
    (ROOT / "results" / "learned_anomaly_metrics.json").write_text(json.dumps(report, indent=2) + "\n", encoding="utf-8")
    print(json.dumps(report["results"], indent=2))


if __name__ == "__main__":
    main()

