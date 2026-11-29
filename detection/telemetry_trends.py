"""Causal gradual-shift monitoring and simulator limit extrapolation."""
from datetime import datetime
import os
import json

import numpy as np

from sensors.machine_simulator import SENSORS

WINDOW = 32
SHIFT = dict(zip(SENSORS, (2.4, .75, 6.0, .42, 2.1)))
LIMITS = {
    "temperature": (("warning", 50, "up"), ("critical", 60, "up")),
    "vibration": (("warning", 8, "up"), ("critical", 14, "up")),
    "humidity": (("warning", 75, "up"), ("warning", 25, "down")),
    "pressure": (("warning", 1.5, "down"), ("critical", 1.0, "down"), ("warning", 6.5, "up")),
    "current": (("warning", 24, "up"), ("critical", 28, "up")),
}


def configured_limits(raw):
    if not raw:
        return LIMITS
    values = json.loads(raw)
    if not isinstance(values, dict) or not values.keys() <= LIMITS.keys():
        raise ValueError("IOT_TREND_LIMITS_JSON must map known sensors to limit lists.")
    for options in values.values():
        if not isinstance(options, list) or any(
            not isinstance(limit, list) or len(limit) != 3 or limit[0] not in ("warning", "critical")
            or type(limit[1]) not in (float, int) or not np.isfinite(limit[1])
            or limit[2] not in ("up", "down") for limit in options
        ):
            raise ValueError("Each threshold limit must contain level, finite value and direction.")
    return {**LIMITS, **values}



def drift_signals(rows):
    if len(rows) < 18:
        return {}
    values = np.asarray(rows[-18:], dtype=float)
    if not np.isfinite(values).all():
        return {}
    block = np.median(values.reshape(3, 6, len(SENSORS)), axis=1)
    steps = np.diff(block, axis=0)
    excursion = block[2] - block[0]
    gradual = {}
    for i, sensor in enumerate(SENSORS):
        change = excursion[i]
        floor = SHIFT[sensor]
        if abs(change) < floor or min(abs(steps[:, i])) < .22 * abs(change):
            continue
        if np.sign(steps[0, i]) != np.sign(steps[1, i]):
            continue
        if np.max(np.abs(np.diff(values[:, i]))) > .42 * abs(change):
            continue
        gradual[sensor] = (float(block[0, i]), float(block[2, i]))
    # Shared movement across several load-linked channels is operating change,
    # not sufficient evidence of sensor drift. Humidity is not load-linked.
    load_channels = {"temperature", "vibration", "pressure", "current"}
    if len(load_channels & gradual.keys()) >= 3:
        return {k: v for k, v in gradual.items() if k not in load_channels}
    return gradual


def threshold_forecasts(samples, horizon_minutes=None):
    """Return per-limit linear projections and a local residual range."""
    limits = configured_limits(os.getenv("IOT_TREND_LIMITS_JSON"))
    horizon = 60 * (horizon_minutes if horizon_minutes is not None else
                    float(os.getenv("IOT_TREND_HORIZON_MINUTES", "5")))
    if not np.isfinite(horizon) or not 0 < horizon <= 3600:
        raise ValueError("IOT_TREND_HORIZON_MINUTES must be greater than 0 and at most 60.")
    if len(samples) < 15:
        return []
    samples = samples[-24:]
    times = np.array([datetime.fromisoformat(row[0].replace("Z", "+00:00")).timestamp()
                      for row in samples])
    elapsed = times - times[-1]
    gaps = np.diff(elapsed)
    if elapsed[0] > -28 or np.any(gaps <= 0) or np.max(gaps) > 4 * np.median(gaps):
        return []
    columns = np.asarray([row[1:] for row in samples], dtype=float)
    centered = elapsed - elapsed.mean()
    variance = float(centered @ centered)
    answers = []
    for index, sensor in enumerate(SENSORS):
        values = columns[:, index]
        if not np.isfinite(values).all():
            continue
        slope = float(centered @ (values - values.mean()) / variance)
        intercept = float(values.mean() - slope * elapsed.mean())
        residual = values - (intercept + slope * elapsed)
        squared_error = float(residual @ residual)
        total = float(np.sum((values - values.mean()) ** 2))
        if not total or abs(slope) < 1e-8:
            continue
        fit = 1 - squared_error / total
        if fit < .82 or abs(values[-1] - values[0]) < SHIFT[sensor] / 2:
            continue
        noise = (squared_error / (len(samples) - 2)) ** .5
        for level, limit, direction in limits[sensor]:
            # Direction belongs to the configured limit, even after crossing.
            down = direction == "down"
            if (down and (slope >= 0 or values[-1] <= limit)
                or not down and (slope <= 0 or values[-1] >= limit)):
                continue
            seconds = (limit - intercept) / slope
            if not 0 < seconds <= horizon:
                continue
            band = 1.96 * noise * (1 + 1/len(samples) + (seconds - elapsed.mean())**2/variance)**.5
            spread = band / abs(slope)
            answers.append({"sensor": sensor, "level": level, "limit": limit,
                            "eta_seconds": round(seconds, 1),
                            "local_range_seconds": [round(max(0, seconds-spread), 1), round(seconds+spread, 1)],
                            "fit_r2": round(fit, 3), "slope_per_minute": round(60*slope, 4),
                            "sample_count": len(samples), "observed_seconds": round(-elapsed[0], 1),
                            "latest": float(values[-1]), "horizon_minutes": horizon / 60})
    return sorted(answers, key=lambda row: row["eta_seconds"])
