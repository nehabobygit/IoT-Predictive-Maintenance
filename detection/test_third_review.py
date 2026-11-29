"""Coverage for transport, simulator analytics and notification delivery."""
from contextlib import closing
from datetime import datetime, timedelta, timezone
import json
import os
from pathlib import Path
import socketserver
import sqlite3
import tempfile
import threading
import unittest
from unittest.mock import patch
from urllib.error import HTTPError
from werkzeug.serving import make_server

from dashboard import app as web
from detection.learned_anomaly import find_anomaly
from detection.telemetry_trends import SHIFT, drift_signals, threshold_forecasts
from messaging import alert_delivery, consumer
from messaging.http_ingest import Mirror
from messaging.message_contract import SENSOR_UNITS, build_metadata, new_id
from sensors.machine_simulator import SENSORS


class SMTPFixture(socketserver.StreamRequestHandler):
    def handle(self):
        self.wfile.write(b"220 localhost test\r\n")
        body = None
        for line in self.rfile:
            command = line.upper().strip()
            if body is not None:
                if command == b".":
                    self.server.captured.append(b"".join(body))
                    body = None
                    self.wfile.write(b"250 queued\r\n")
                else:
                    body.append(line)
            elif command.startswith(b"EHLO"):
                self.wfile.write(b"250 localhost\r\n")
            elif command == b"DATA":
                body = []
                self.wfile.write(b"354 End with dot\r\n")
            elif command == b"QUIT":
                self.wfile.write(b"221 bye\r\n")
                return
            else:
                self.wfile.write(b"250 ok\r\n")


def event(**changes):
    data = build_metadata(message_type="sensor_reading", source="simulated_sensor",
                          run_id=new_id(), asset_id="SIM-MOTOR-001", units=SENSOR_UNITS["simulated_sensor"],
                          synthetic_fields=list(SENSORS), source_channels={"fixture": "third-review"})
    return {**data, "readings": dict(zip(SENSORS, (40, 3, 50, 4, 12))), **changes}


class TelemetryTests(unittest.TestCase):
    def test_drift_detects_each_sensor_and_rejects_spikes(self):
        for index, sensor in enumerate(SENSORS):
            with self.subTest(sensor=sensor):
                rows = [[40., 3., 50., 4., 12.] for _ in range(18)]
                rows[-1][index] += SHIFT[sensor] * 8
                self.assertEqual(drift_signals(rows), {})
                for i, row in enumerate(rows):
                    row[index] = rows[0][index] + SHIFT[sensor] * i/9
                self.assertEqual(set(drift_signals(rows)), {sensor})
                self.assertEqual(drift_signals(rows[:10]), {})

    def test_threshold_horizon_direction_and_time_evidence(self):
        now = datetime(2026, 1, 1, tzinfo=timezone.utc)
        samples = [((now + timedelta(seconds=2*i)).isoformat(), 36+i*.4, 3, 50, 4, 12)
                   for i in range(24)]
        projected = threshold_forecasts(samples, 2)
        warning = next(row for row in projected if row["sensor"] == "temperature")
        self.assertAlmostEqual(warning["eta_seconds"], 24, places=1)
        self.assertEqual(warning["local_range_seconds"], [24., 24.])
        self.assertEqual(threshold_forecasts(samples, .2), [])
        self.assertEqual(threshold_forecasts(samples[::-1], 2), [])

    def test_learned_inference_and_unregistered_profile(self):
        normal = dict(zip(SENSORS, (39, 2.6, 47, 4.4, 11)))
        self.assertIsNone(find_anomaly("SIM-MOTOR-001", normal))
        self.assertIsNone(find_anomaly("UNKNOWN", normal))
        sensor, evidence = find_anomaly("SIM-MOTOR-001", {**normal, "current": 23})
        self.assertEqual(sensor, "current")
        self.assertIn("learned center", evidence)


class RuntimeTests(unittest.TestCase):
    def setUp(self):
        folder = tempfile.TemporaryDirectory()
        self.addCleanup(folder.cleanup)
        self.db = Path(folder.name) / "test.db"
        for module in (consumer, web):
            mocked = patch.object(module, "DB_PATH", self.db)
            mocked.start()
            self.addCleanup(mocked.stop)
        consumer.create_database()
        with closing(sqlite3.connect(self.db)) as db, db:
            web.create_maintenance_tables(db)
            web.init_accounts(db)

    def test_http_ingest_network_and_replay_idempotency(self):
        token = "test-credential-long-enough-to-check"
        httpd = make_server("127.0.0.1", 0, web.app, threaded=True)
        thread = threading.Thread(target=httpd.serve_forever, daemon=True)
        thread.start()
        try:
            url = f"http://127.0.0.1:{httpd.port}/api/ingest"
            with self.assertRaises(ValueError):
                Mirror(url, token)
            client = Mirror(url, token, allow_local_http=True)
            wrong = Mirror(url, "wrong-credential-long-enough", allow_local_http=True)
            with patch.dict(os.environ, {"IOT_INGEST_TOKEN": token, "IOT_INGEST_ALLOW_HTTP": "1"}):
                with self.assertRaises(HTTPError) as denied:
                    wrong.post(event())
                self.assertEqual(denied.exception.code, 401)
                data = event()
                self.assertEqual(client.post(data), 201)
                self.assertEqual(client.post(data), 200)
                with self.assertRaises(HTTPError) as malformed:
                    client.post({"readings": {}})
                self.assertEqual(malformed.exception.code, 400)
            with closing(sqlite3.connect(self.db)) as db:
                self.assertEqual(db.execute("SELECT actual_anomaly FROM sensor_readings").fetchall(), [(None,)])
        finally:
            httpd.shutdown()
            httpd.server_close()
            thread.join(timeout=3)

    def test_late_data_does_not_replace_live_state_or_score(self):
        data = event(timestamp="2026-11-26T14:00:20.000Z", actual_anomaly=0)
        self.assertEqual(consumer.process_sensor_message(data), "stored")
        late = {**data, "timestamp": "2026-11-26T14:00:10Z", "event_id": new_id()}
        self.assertEqual(consumer.process_sensor_message(late), "stored_late")
        with closing(sqlite3.connect(self.db)) as db:
            self.assertEqual(db.execute("SELECT COUNT(*) FROM sensor_readings").fetchone()[0], 2)
            self.assertEqual(web.monitoring_snapshot(db)["machines"][0]["timestamp"], data["timestamp"])
            self.assertEqual(db.execute("SELECT COUNT(*) FROM threshold_projections").fetchone()[0], 1)

    def test_sse_authentication_and_reconnection_watermark(self):
        with web.app.test_client() as client:
            self.assertEqual(client.get("/api/events").status_code, 401)
            with client.session_transaction() as session:
                session.update(operator="fixture", role="viewer")
            first = client.get("/api/events", buffered=False)
            self.assertEqual(first.mimetype, "text/event-stream")
            stream = iter(first.response)
            self.assertIn(b"retry: ", next(stream))
            entry = next(stream)
            self.assertIn(b"event: changed", entry)
            since = entry.decode().splitlines()[0].removeprefix("id: ")
            first.close()
            consumer.process_sensor_message(event(actual_anomaly=0))
            next_response = client.get("/api/events", headers={"Last-Event-ID": since}, buffered=False)
            stream = iter(next_response.response)
            next(stream)
            self.assertNotEqual(next(stream).decode().splitlines()[0], "id: " + since)
            next_response.close()

    def test_smtp_delivery_deduplication_and_retry(self):
        with socketserver.TCPServer(("127.0.0.1", 0), SMTPFixture) as smtp:
            smtp.captured = []
            thread = threading.Thread(target=smtp.serve_forever, daemon=True)
            thread.start()
            try:
                variables = {"SMTP_HOST": "127.0.0.1", "SMTP_TLS": "local-test", "SMTP_USERNAME": "",
                             "SMTP_FROM": "from@example.test", "SMTP_TO": "to@example.test",
                             "SMTP_PORT": str(smtp.server_address[1]), "EMAIL_ALERT_LEVELS": "MEDIUM,HIGH"}
                with patch.dict(os.environ, variables):
                    with closing(sqlite3.connect(self.db)) as db, db:
                        for severity in ("MEDIUM", "MEDIUM", "HIGH"):
                            cursor = db.execute("""
                                INSERT INTO alerts(asset_id, sensor, reading, unit, severity, category, recommendation, timestamp)
                                VALUES ('SIM-MOTOR-001', 'current', 12, 'A', ?, 'fixture', 'Inspect motor', '2026-01-01T00:00:00Z')
                            """, (severity,))
                            alert_delivery.enqueue(cursor, cursor.lastrowid, severity)
                    self.assertTrue(alert_delivery.deliver_one(self.db))
                    def failed(*args):
                        raise OSError("fixture")
                    self.assertTrue(alert_delivery.deliver_one(self.db, failed))
                    self.assertFalse(alert_delivery.deliver_one(self.db))
                    with closing(sqlite3.connect(self.db)) as db, db:
                        state = db.execute("SELECT status, attempts FROM alert_deliveries ORDER BY id").fetchall()
                        self.assertEqual(state, [("delivered", 1), ("retry", 1)])
                        db.execute("UPDATE alert_deliveries SET next_attempt=0 WHERE status='retry'")
                    self.assertTrue(alert_delivery.deliver_one(self.db))
                    self.assertEqual(len(smtp.captured), 2)
                    self.assertIn(b"MEDIUM maintenance alert", smtp.captured[0])
                    self.assertIn(b"HIGH maintenance alert", smtp.captured[1])
            finally:
                smtp.shutdown()
                thread.join(timeout=3)


if __name__ == "__main__":
    unittest.main()
