"""Normal-only, asset-specific multivariate anomaly scoring for the simulator."""
from functools import lru_cache
import json
from pathlib import Path

import numpy as np

from sensors.machine_simulator import SENSORS

ROOT = Path(__file__).resolve().parents[1]
MODEL_PATH = ROOT / "models" / "live_anomaly_gaussian.json"


@lru_cache(maxsize=1)
def load_anomaly_model():
    return json.loads(MODEL_PATH.read_text(encoding="utf-8"))


def score_values(parameters, rows):
    scaled = (np.asarray(rows) - parameters["center"]) / parameters["scale"]
    distance = np.einsum("...i,ij,...j->...", scaled, parameters["precision"], scaled)
    return distance, scaled


def find_anomaly(asset, readings):
    parameters = load_anomaly_model()["assets"].get(asset)
    if not parameters:
        return None
    values = [readings[name] for name in SENSORS]
    score, scaled = score_values(parameters, values)
    if score <= parameters["threshold"]:
        return None
    top = sorted(range(len(SENSORS)), key=lambda i: abs(scaled[i]), reverse=True)[:2]
    evidence = "; ".join(f"{SENSORS[i]} {values[i]:g} vs learned center {parameters['center'][i]:.2f} ({scaled[i]:+.1f} scale units)"
                         for i in top)
    return SENSORS[top[0]], (f"Learned multivariate score {score:.1f} exceeds {parameters['threshold']:.1f}. "
                             f"Largest marginal deviations: {evidence}.")

