"""Publish controlled simulator-only demo cases over authenticated MQTT."""
import argparse
from datetime import datetime, timedelta, timezone
import json
from threading import Event

import paho.mqtt.client as mqtt

from detection.telemetry_trends import SHIFT
from messaging.message_contract import SENSOR_UNITS, build_metadata, new_id
from messaging.mqtt_security import connect_configured
from sensors.machine_simulator import SENSORS

BASE = dict(zip(SENSORS, (39.0, 2.6, 47.0, 4.4, 11.0)))


def events(asset):
    base_time = datetime.now(timezone.utc)

    def stream(asset_id, samples, tag):
        run = new_id()
        for index, readings in enumerate(samples):
            metadata = build_metadata(
                message_type="sensor_reading", source="simulated_sensor", run_id=run, asset_id=asset_id,
                units=SENSOR_UNITS["simulated_sensor"], synthetic_fields=list(SENSORS),
                source_channels={"fixture": "third-review", "case": tag},
            )
            moment = base_time - timedelta(seconds=2*(len(samples)-1-index))
            metadata.update(timestamp=moment.isoformat(timespec="milliseconds").replace("+00:00", "Z"),
                            readings=readings, actual_anomaly=int(index > 0 or len(samples) == 1))
            yield metadata

    yield from stream("SIM-MOTOR-001", [{**BASE, "current": 23}], "learned")
    yield from stream("SIM-MOTOR-001", [{**BASE, "temperature": 76}], "rule")
    for sensor in SENSORS:
        points = [{**BASE, sensor: BASE[sensor] + SHIFT[sensor]*i/9} for i in range(18)]
        yield from stream(asset, points, f"drift-{sensor}")
    points = [{**BASE, "temperature": 36 + .4*i} for i in range(24)]
    yield from stream(asset, points, "threshold-forecast")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--trend-asset", default="DEMO-TREND-001")
    args = parser.parse_args()
    ready = Event()
    client = mqtt.Client(mqtt.CallbackAPIVersion.VERSION2)

    def connected(client, userdata, flags, reason, properties):
        if not reason.is_failure:
            ready.set()

    client.on_connect = connected
    connect_configured(client, "publisher")
    client.loop_start()
    published = {}
    try:
        if not ready.wait(8):
            raise RuntimeError("MQTT did not authenticate.")
        for message in events(args.trend_asset):
            # Round trips intentionally use the same schema as the ordinary publisher.
            receipt = client.publish("factory/sensors", json.dumps(message, allow_nan=False), qos=1)
            receipt.wait_for_publish(timeout=8)
            if not receipt.is_published():
                raise TimeoutError("MQTT did not acknowledge the demonstration event.")
            published[message["source_channels"]["case"]] = message["event_id"]
    finally:
        client.disconnect()
        client.loop_stop()
    print(json.dumps(published))


if __name__ == "__main__":
    main()

