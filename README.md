
# IoT-Based Predictive Maintenance System

## Faculty Mentors

| Sl. No. | Name | E-Mail ID |
|:---:|---|---|
| 1 | Dr. J. Naveen | naveen.j@christuniversity.in |
| 2 | Dr. Rakoth Kandan Sambandam | rakoth.kandan@christuniversity.in |

## Student Team Details

| Sl. No. | Name | Register Number | Class | E-Mail ID |
|:---:|---|:---:|---|---|
| 1 | Amy Jaison | 2460326 | 6 BTCS A | amy.jaison@btech.christuniversity.in |
| 2 | Christa Fijo | 2460351 | 6 BTCS B | christa.fijo@btech.christuniversity.in |
| 3 | Neha Tresa Boby | 2460411 | 6 BTCS C | neha.tresa@btech.christuniversity.in |
| 4 | Rosepriya Franci George | 2460337 | 6 BTCS C | rosepriya.franci@btech.christuniversity.in |
| 5 | Nithin Krishna K | 2462521 | 6 BTCS IoT | nithin.krishna@btech.christuniversity.in |
| 6 | Adwaith Anilkumar | 2462503 | 6 BTCS IoT | adwaith.anilkumar@btech.christuniversity.in |

---

## Project overview

**Implementation reviewed on 29 November 2026.** This academic project demonstrates how an operator can monitor equipment, detect abnormal behaviour, assess short-term degradation risk and manage maintenance from the resulting alerts. The live demonstration uses three simulated motors. A separate SKAB replay demonstrates ingestion of recorded test-rig data, and AI4I replay demonstrates classification of concurrent failures.

The system supports condition monitoring and maintenance decisions. The performance figures below come from simulator or benchmark data. Field performance, hardware failure horizons and remaining useful life still require validation.

## System architecture

```text
Three simulated motors ─┐
SKAB sensor replay ──────┼─> Mosquitto over TLS ─> MQTT consumer ─> SQLite (WAL)
AI4I row replay ─────────┘                          │                │
                                                    │                └─> Flask/Plotly dashboard
                                                    │                     ├─> SSE change events
                                                    │                     └─> Alert-linked tasks and audit
                                                    └─> SQLite notification outbox
                                                         └─> Optional email, Telegram or webhook

Live publisher ──> Optional HTTPS telemetry mirror ──> /api/ingest
                                                        └─> Shared sensor processing and SQLite
```

Python 3.12, NumPy, Paho MQTT, Mosquitto, SQLite, Flask and Plotly implement the pipeline. MQTT uses QoS 1 on `factory/sensors` for live and SKAB sensor data and `factory/ai4i/replay` for AI4I records. Versioned messages carry an event UUID, a run ID, source metadata and units. Validation checks the payload and registered sensor source. Event IDs allow the application to discard duplicates across redelivery and across MQTT and HTTP ingestion. Late telemetry is stored for historical queries. Live state and forecasts follow the newest event time.

### Live assets and detection

- **Live sensors.** `SIM-MOTOR-001`, `SIM-MOTOR-002` and `SIM-MOTOR-003` each publish temperature (°C), vibration (mm/s), relative humidity (%), pressure (bar) and current (A). Each motor has its own profile and history. The source-bound registry provides asset IDs, names and equipment types through the authenticated `/api/assets` endpoint. Additional assets can be configured using an `IOT_ASSET_REGISTRY` JSON file. In Compose, place it in the mounted data directory and use its container path.
- **Hybrid rules.** The simulator detector checks hard limits, spikes and persistent deviations. It uses corroborating movements in temperature, vibration, pressure and current to identify gradual equipment degradation. Findings retain a category, explanation and severity. Alert cooldown limits repeated notifications from the same condition.
- **Learned detection.** A normal-only covariance model scores the five sensors against the registered simulator asset’s healthy profile. The consumer reports a learned finding alongside the engineering rules and drift checks when that sensor has no existing finding for the reading. A model profile is required for learned scoring.
- **Sensor drift and threshold estimates.** The drift check compares consecutive window medians for sustained changes, rejects dominant single jumps and accounts for shared load changes. The trend projection uses recent, time-ordered readings to estimate when a signal may reach a configured warning or critical limit. It shows an estimated crossing time and a range derived from the local fit when the trend qualifies. `IOT_TREND_HORIZON_MINUTES` defaults to five minutes, and `IOT_TREND_LIMITS_JSON` can override limits.
- **Six-sample forecast.** A separate weighted logistic regression estimates simulated degradation onset within six samples, or 12 seconds at the simulator’s two-second cadence. Its inputs use recent temperature, vibration, pressure and current. Threshold-crossing estimates and the degradation forecast serve different purposes.
- **SKAB and AI4I replay.** `SKAB-VALVE1` retains recorded source timestamps and acceleration in `g`. Its simulated humidity is explicitly marked and excluded from anomaly scoring. Live SKAB replay uses rolling Z-scores, while the robust-reference evaluation runs offline. AI4I replay stores predictions and ground truth by run using the saved random forest and its separate input schema.

### Dashboard and maintenance workflow

The dashboard provides a machine selector, current status and readings, sensor charts and history, anomalies and alerts, threshold projections, AI4I replay results, and model evaluation summaries. The authenticated `/api/events` stream sends Server-Sent Events (SSE) when data changes. The browser refreshes the dashboard content without a full page reload and defers updates during active form editing. The stream supports reconnection using the last event ID.

The first registered account becomes the administrator. Individually named operators and viewers are provisioned using the account command. Administrators and operators can acknowledge alerts, schedule a task from an alert, assign an engineer and priority, update the assignment and complete the task with notes. New tasks inherit the alert’s asset and can use its maintenance recommendation. The database records the actor, timestamp and action details, including before-and-after values for assignment changes. Viewers can read the dashboard and histories. Earlier tasks without alert provenance remain readable.

### Security and optional integrations

- **MQTT and dashboard.** MQTT requires authenticated TLS with certificate and hostname verification. Broker ACLs allow publisher identities to write and consumer identities to read the two project topics. Dashboard accounts use hashed passwords, login throttling, session cookies and CSRF protection for state-changing forms. Flask debug mode is disabled. The default Compose ports bind to loopback. Native HTTPS uses `DASHBOARD_TLS_CERT` and `DASHBOARD_TLS_KEY`. For HTTPS termination at a reverse proxy, set `DASHBOARD_SECURE_COOKIE=1` and a private, persistent `DASHBOARD_SECRET_KEY`. The AI4I model loader restricts model paths and verifies the configured file digest before deserialising.
- **Remote telemetry.** The optional HTTPS publisher mirror queues copies after MQTT acknowledgement. The receiver authenticates a bearer token and applies the shared validation, asset registration and event deduplication rules. The mirror retries transient failures with a bounded in-memory queue. The receiver can accept telemetry with no ground-truth label.
- **Notifications.** The consumer can deliver alerts from a durable SQLite outbox through SMTP email, Telegram or a maintenance webhook. Channel-specific severity filters, deduplication and retry with backoff are available. The authenticated `/api/notification-deliveries` endpoint shows delivery status. Loopback SMTP was tested. External SMTP, Telegram, webhook delivery and remote production hosting remain unverified.

[Operations guide and integration settings](docs/OPERATIONS.md)

## Installation and operation

### Docker quick start on Windows

Use PowerShell, Python 3.12, Docker Desktop with the Linux engine and Compose v2, and OpenSSL. The setup helper can also locate OpenSSL in a standard Git for Windows installation. Run these commands from the project root. Choose a new runtime directory and unused host ports for the first setup.

```powershell
python -m venv venv
.\venv\Scripts\python.exe -m pip install -r requirements.txt
$dev = Join-Path $env:USERPROFILE 'iot-maintenance-dev'
.\venv\Scripts\python.exe -m docker.setup_development --directory $dev --dashboard-port 5000 --mqtt-port 8883
docker compose --env-file "$dev/.env" config --quiet
docker compose --env-file "$dev/.env" up -d --build --wait --wait-timeout 120
docker compose --env-file "$dev/.env" ps
```

The helper creates an isolated data directory, a development certificate, broker password hashes and role ACLs, and a private environment file. It copies the AI4I dataset and bundled SKAB `valve1/0.csv` replay fixture when present. For additional SKAB recordings, copy the required files into the mounted data directory under `SKAB-master/data/valve1/`. The Docker image excludes the upstream SKAB tree.

Open [the local dashboard](http://localhost:5000), create the first administrator and sign in. Use the generated host port if you changed the default. Compose runs `mqtt`, `consumer`, `publisher` and `dashboard`. Their health checks cover the MQTT listener, subscription readiness, recent publisher acknowledgements and dashboard database access. Reuse the same environment file for subsequent starts. Use `docker compose --env-file "$dev/.env" logs --tail 100` to diagnose startup and `docker compose --env-file "$dev/.env" stop` to stop services while retaining runtime state.

For a manual Compose installation, set `MQTT_SECURITY_DIR` to a private directory containing `server.crt`, `server.key`, `project_passwords.txt` and `project_acl.txt`. The certificate must cover the internal hostname `mqtt` and any hostname used by host clients. Supply the matching `MQTT_PUBLISHER_PASSWORD` and `MQTT_CONSUMER_PASSWORD` in a private environment file. Set `IOT_DATA_DIR` for the shared data mount and `DASHBOARD_HOST_PORT` or `MQTT_HOST_PORT` to override loopback ports.

### Replays and accounts

With the stack running and `$dev` set as above, run the following from the project root. The account command prompts for the password interactively.

```powershell
docker compose --env-file "$dev/.env" exec publisher python -m messaging.ai4i_replay_publisher --limit 100
docker compose --env-file "$dev/.env" exec publisher python -m sensors.skab_replay --limit 40
docker compose --env-file "$dev/.env" exec dashboard python -m dashboard.accounts engineer_a operator
docker compose --env-file "$dev/.env" exec dashboard python -m dashboard.accounts observer viewer
```

### Native Windows operation

Set up the Python 3.12 environment as above and install Mosquitto locally. Prepare a private native copy of [the broker configuration](docker/mosquitto.conf), replacing the container paths for the certificate, key, password file and ACL with native paths. Bind the local demonstration listener to loopback. Use a certificate valid for the hostname in `MQTT_HOST`. Create the `maintenance_publisher` and `maintenance_consumer` password entries using the interactive `mosquitto_passwd` command, and grant the topic permissions described above in the ACL. If enabling native broker persistence, set a writable private persistence directory.

Start each process in its own terminal from the project root. Set `MQTT_HOST`, `MQTT_PORT`, `MQTT_CERT_FILE` and the corresponding role password for each MQTT client. Set the same `IOT_DB_PATH` for the consumer and dashboard if overriding the default `data/sensor_readings.db`.

```powershell
mosquitto -c "C:\path\to\private\mosquitto.conf"
.\venv\Scripts\python.exe -m messaging.consumer
.\venv\Scripts\python.exe -m messaging.publisher
.\venv\Scripts\python.exe -m dashboard.app
```

Open [the local dashboard](http://localhost:5000). Run the replay modules using the publisher’s MQTT settings and the repository datasets. Run `python -m dashboard.accounts USER operator` or `viewer` with the same database setting as the dashboard. See the operations guide for HTTPS and optional per-service environment files.

### Broker recovery, SQLite backup and restore

Compose persists broker state in the `mqtt-state` named volume. The consumer uses a stable subscriber ID, reconnects, and acknowledges valid messages after processing. Use a unique subscriber ID for each independent consumer on a shared broker. The consolidated acceptance run recovered six queued valid events exactly once after a graceful broker restart and persisted new telemetry afterwards. Messages held only in publisher memory can be lost if the process or host stops.

The database records telemetry, alerts, replay classifications, live forecasts, task history and notification delivery state. Run an online snapshot on demand with `--once`, or supervise the backup command without arguments for a snapshot every 24 hours. The utility retains seven managed snapshots. It prints the snapshot path and checks SQLite integrity when copying and restoring. Restore uses a new path and refuses to overwrite the active database or an existing destination.

```powershell
docker compose --env-file "$dev/.env" exec dashboard python -m detection.auto_backup --once
$snapshot = '/app/data/backups/REPLACE_WITH_PRINTED_FILENAME.db'
docker compose --env-file "$dev/.env" exec dashboard python -m detection.auto_backup --restore $snapshot /app/data/restore-test.db
```

For native operation use `.\venv\Scripts\python.exe -m detection.auto_backup` with the same database setting, or pass `--database` explicitly. Keep database and snapshot files private because they include account hashes and operational records. The consolidated report records a successful restore with matching counts and preserved alert, asset and maintenance links.

## Performance and evaluation

All metrics are taken from the saved evaluation reports. Confusion counts are shown as **TP / FP / FN / TN**. A false-positive rate is the share of normal readings flagged. Each comparison below uses its own test data and labels.

### Simulator anomaly detection with engineering rules

The grouped benchmark scored **6,000** simulator readings on seeds 600–619 after selecting the cross-sensor rule on separate seeds.

| Detector | Accuracy | Precision | Recall | F1 | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|
| Rolling Z-score | 63.65% | 55.41% | 96.20% | 70.31% | 2,583 / 2,079 / 102 / 1,236 |
| Prior hybrid | 74.93% | 88.17% | 50.80% | 64.46% | 1,364 / 183 / 1,321 / 3,132 |
| Hybrid with cross-sensor degradation rule | 82.12% | 90.75% | 66.85% | 76.99% | 1,795 / 183 / 890 / 3,132 |

The cross-sensor rule recovered **431** more anomalous readings than the prior hybrid at the same **183** false positives. Compared with rolling Z-scores, it cut false positives by **1,896** with lower recall. It detected all **534** labelled episodes. The injected faults run on an accelerated schedule, which limits interpretation of false alarms per shift. [Grouped simulator results](results/simulator_grouped_metrics.json)

### Learned five-sensor anomaly detection

This newer comparison used **6,000** readings from separate simulator test seeds 900–919. Training, operating-point selection and test seeds were disjoint.

| Detector | Accuracy | Precision | Recall | F1 | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|
| Engineering rules | 82.33% | 85.50% | 70.54% | 77.30% | 1,805 / 306 / 754 / 3,135 |
| Learned model alone | 93.75% | 95.27% | 89.80% | 92.46% | 2,298 / 114 / 261 / 3,327 |
| Combined live detector | 89.10% | 84.93% | 90.50% | 87.63% | 2,316 / 411 / 243 / 3,030 |

The learned model alone cut point false positives from **306 to 114** relative to engineering rules, corresponding to **8.89% to 3.31%**. The combined detector caught **18** more anomalous readings than the learned model alone and produced **297** more false positives. All three detected all **528** labelled simulator episodes. The measured F1 for the combined live detector is **87.63%**. [Learned and combined detector results](results/learned_anomaly_metrics.json)

### SKAB recorded test-rig evaluation

The grouped protocol selected parameters on `valve1` and scored **18,161** readings across **18** sequences from `valve2` and `other`. Each sequence used a causal 60-reading warm-up excluded from scoring. Earlier exploratory work had examined the final groups.

| Detector | Accuracy | Precision | Recall | F1 | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|
| Rolling Z-score | 48.74% | 37.98% | 59.68% | 46.42% | 4,033 / 6,585 / 2,725 / 4,818 |
| Validation-selected robust reference | 55.34% | 43.86% | 71.46% | 54.36% | 4,829 / 6,181 / 1,929 / 5,222 |

The robust reference produced **404** fewer point false positives (**57.75% to 54.21%**). It detected **17 of 18** labelled episodes, compared with **18 of 18** for the rolling baseline. Grouped false alarms decreased from **2,704 to 1,257** over **5.4675 recorded hours**, leaving a high false-alarm burden. Other saved SKAB flow and random forest experiments use different inputs or protocols. The dashboard reports the grouped benchmark. [Grouped SKAB results](results/skab_grouped_metrics.json) · [Labelled fixture](results/skab_grouped_fixture.csv.gz)

### AI4I concurrent failure classification

AI4I is synthetic tabular data with concurrent failure labels. The original and improved forests share a stratified **70/15/15** split with **1,501** holdout records and **51** failures. Model selection and threshold tuning used validation data.

| Classifier | Accuracy | Precision | Recall | F1 | ROC AUC | PR AUC | TP / FP / FN / TN |
|---|---:|---:|---:|---:|---:|---:|---:|
| Always normal | 96.60% | 0.00% | 0.00% | 0.00% | 50.00% | 3.40% | 0 / 0 / 51 / 1,450 |
| Original random forest | 97.80% | 70.45% | 60.78% | 65.26% | 96.54% | 69.77% | 31 / 13 / 20 / 1,437 |
| Improved random forest | 99.20% | 100.00% | 76.47% | 86.67% | 97.08% | 87.76% | 39 / 0 / 12 / 1,450 |

The improved forest cut false positives from **13 to 0** and the false-negative rate from **39.22% to 23.53%** on this holdout. The miss audit identifies tool wear in nine of the twelve remaining misses. A separate UDI-ordered sensitivity test reached **74.07% F1**. [AI4I metrics](results/ai4i_improved_metrics.json) · [Miss audit](results/ai4i_miss_audit.json)

### Simulator-based degradation forecasting

The weighted logistic regression was evaluated on **4,518** readings from independent simulated episodes, with a six-sample forecast horizon.

| Accuracy | Precision | Recall | F1 | ROC AUC | PR AUC | TP / FP / FN / TN |
|---:|---:|---:|---:|---:|---:|---:|
| 99.20% | 94.66% | 91.85% | 93.23% | 99.92% | 98.77% | 248 / 14 / 22 / 4,234 |

The model warned on all **45** labelled simulator failure episodes with a median lead of **six samples**. [Simulator forecast results](results/live_maintenance_metrics.json)

## Automated tests and demonstration evidence

| Evidence | Result |
|---|---|
| Consolidated acceptance, 26 November 2026 | **32/32** passed on Windows with Python 3.12 and **32/32** in Docker on Linux ARM64. The report records browser, maintenance, broker recovery, SQLite restore and security checks. |
| Expanded Docker suite, 28 November 2026 | A saved local Linux test log records **39 tests**, all passing. |
| Expanded Windows suite | The prior local README records **39 passing tests**. The separate Windows execution log was unavailable during the 29 November review. |
| Hosted GitHub Actions | Configured for pushes and pull requests on `main` and manual runs. The 39-test working-tree suite has a local workflow update. A hosted run for that update is unverified. |

The expanded suite covers drift, threshold projections, learned scoring, HTTP ingestion and replay deduplication, late telemetry, SSE authentication and reconnection, and notification delivery behaviour using a local SMTP fixture. Run the configured suite from the project root.

```powershell
.\venv\Scripts\python.exe -m unittest detection.test_consumer_integration detection.test_ai4i_integration detection.test_detector detection.test_live_system detection.test_review_workflow detection.test_third_review -q
```

The Docker equivalent uses the same command after `docker compose --env-file "$dev/.env" exec dashboard`, with `python` in place of the Windows virtual-environment executable. For benchmark inspection, use the saved reports above. The corresponding evaluation and training scripts are in `detection/`.

[Consolidated completion report](FINAL_CONSOLIDATED_PROJECT_COMPLETION_REPORT.md) · [Review tracker](CONSOLIDATED_REVIEW_COMPLETION_TRACKER.md) · [Prior project audit](PROJECT_AUDIT.md)

Demo captures show [learned alerts](docs/demo/learned-alerts.png), [threshold estimates](docs/demo/threshold-forecast.png), [maintenance audit history](docs/demo/maintenance-audit.png) and [model evaluation](docs/demo/model-evaluation.png).

## Project structure

```text
.
├── dashboard/                 Flask app, account provisioning, maintenance and monitoring
│   └── static/live.js         SSE-driven dashboard updates
├── messaging/                 MQTT clients, asset registry, message validation and optional integrations
├── sensors/                   Three-motor simulator and SKAB replay
├── detection/                 Detection, forecasting, benchmarks, tests and SQLite backup
├── models/                    Saved model artefacts used by the runtime and experiments
├── results/                   Saved evaluation reports and the grouped SKAB fixture
├── data/                      AI4I data and bundled SKAB source material
├── docker/                    Broker configuration and development setup
├── docs/                      Operations guide and simulator demo material
├── .github/workflows/         Automated Python checks and tests
├── Dockerfile                 Python service image
├── docker-compose.yml         Local four-service deployment
├── requirements.txt           Pinned Python dependencies
└── run_tests.bat              Windows test launcher
```

The simulator generates its own labelled data. SKAB records a laboratory test rig, and AI4I is a synthetic UCI dataset. Provenance, attribution and the bundled SKAB notices are documented separately. [Dataset attribution](DATASET_ATTRIBUTION.md)

## Industrial applications and future scope

The workflow demonstrates how a maintenance team could monitor motor-driven equipment in manufacturing, review gradual degradation, prioritise inspections and track maintenance actions. Deployment on physical assets would require representative healthy and fault data, calibration by equipment type, a prospective false-alarm and alert-delay study, and validation of lead time against real failures. Larger deployments would also need load and retention testing for the SQLite storage path and verification of the chosen external integrations. The current system provides operator decision support and has no physical actuation path.
