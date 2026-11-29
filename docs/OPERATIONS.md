# Operations and optional integrations

## Local and native deployment

Compose binds the dashboard and TLS broker to loopback. `DASHBOARD_HOST_PORT`, `MQTT_HOST_PORT`, `IOT_DATA_DIR` and `MQTT_SECURITY_DIR` select ports and mounts. `IOT_ASSET_REGISTRY` points to an optional asset JSON file. For Compose, place it in the data mount and specify `/app/data/<file>.json`. Use a unique `MQTT_CONSUMER_CLIENT_ID` per subscriber on a shared broker.

For native Windows service execution, start Mosquitto with a native copy of `docker/mosquitto.conf` that points to your generated certificate, key, password and ACL files. In separate terminals run `python -m messaging.consumer`, `python -m messaging.publisher`, and `python -m dashboard.app`. Set `MQTT_HOST`, `MQTT_PORT`, `MQTT_CERT_FILE`, and the corresponding role password in each MQTT process. Configure `IOT_DB_PATH` identically for the consumer and dashboard. TLS and authentication are required by the normal MQTT clients. Debug mode is disabled.

First dashboard registration creates an administrator. Host operators can use `python -m dashboard.accounts USER operator` or `viewer` to add accounts. Operator changes and the acting account are recorded. For native HTTPS use `DASHBOARD_TLS_CERT` and `DASHBOARD_TLS_KEY`; in shared deployments set a private persistent `DASHBOARD_SECRET_KEY` and `DASHBOARD_SECURE_COOKIE=1` behind HTTPS.

## Authenticated remote telemetry

`POST /api/ingest` receives the same versioned five-sensor envelope defined by `messaging/message_contract.py`, including asset, event/run IDs, UTC time, units, source and readings. An independent producer can omit `actual_anomaly`. The HTTP route leaves an unavailable label null. The server validates the registered source and deduplicates UUIDs. Late packets are retained for historical queries and do not replace the newest dashboard state or generate retroactive forecasts.

Configure the receiver with `IOT_INGEST_TOKEN` (at least 24 characters). Expose the receiver through a trusted HTTPS endpoint. With a tightly controlled terminating proxy that sets the protocol header, `IOT_TRUST_PROXY=1` enables a single trusted protocol hop. Keep the upstream Flask listener private. The receiver accepts only JSON with Content-Length up to 16 KiB. It returns 201 for stored data, 200 for a duplicate, 400 for invalid telemetry, 401 for invalid credentials, and 503 for transient SQLite errors.

Configure the publisher with `IOT_INGEST_URL` (the complete HTTPS URL including `/api/ingest`), `IOT_INGEST_TOKEN`, and optionally `IOT_INGEST_CA_FILE` for a privately issued CA mounted in the container. MQTT publishes independently; the bounded HTTP mirror queues events after MQTT acknowledgment and retries transient failures. Its queue is in memory. Persistent remote outages or publisher exit can lose queued copies. The MQTT primary path remains available.

`IOT_INGEST_ALLOW_HTTP=1` is an explicit loopback-only test mode for sender and receiver. Other hosts require HTTPS. No remote provider or production URL was supplied. A deployment needs a server, trusted certificate, configured token, and asset registration.

## Notifications

Run the consumer as the single outbox worker for an SQLite deployment. Use optional `.env.consumer` (or `IOT_CONSUMER_ENV` to select a private file), `.env.dashboard`, and `.env.publisher` files to pass each process only its relevant settings. Git ignores `.env.*`.

| Channel | Environment settings |
|---|---|
| Email | `SMTP_HOST`, `SMTP_PORT`, `SMTP_TLS` (`starttls` or `ssl`), `SMTP_FROM`, `SMTP_TO`, optional `SMTP_USERNAME`, `SMTP_PASSWORD`, `SMTP_CA_FILE`, and `EMAIL_ALERT_LEVELS` |
| Telegram | `TELEGRAM_BOT_TOKEN`, `TELEGRAM_CHAT_ID`, and `TELEGRAM_ALERT_LEVELS` |
| Existing webhook | `MAINTENANCE_WEBHOOK_URL`, optional `MAINTENANCE_WEBHOOK_TOKEN`, and `WEBHOOK_ALERT_LEVELS` |

Email and Telegram default to MEDIUM,HIGH. The existing webhook defaults to HIGH. Failed sends retry with backoff up to five attempts. The authenticated `/api/notification-deliveries` route reports pending, retry, delivered, cancelled, or failed states. One channel delivery is queued per alert and further matching unresolved alerts are suppressed until acknowledgment. A provider accepting a send just before a process failure can still generate a retry. SMTP was tested against a loopback fixture. External SMTP, Telegram and webhook delivery require credentials and were outside the executed provider tests.

## Threshold projections and storage

`IOT_TREND_HORIZON_MINUTES` defaults to five minutes. `IOT_TREND_LIMITS_JSON` can override selected sensor limits, for example `{"temperature":[["warning",50,"up"],["critical",60,"up"]]}`. Detection uses the recent ordered history for the same asset, source, run and channels. The displayed range is derived from local fit residuals. It has no field-calibration claim. Gradual shifts indicate repeated changes across windows without a dominant jump. A sensor calibration diagnosis still requires inspection.

SQLite WAL, indexed stream windows, and online verified backup are suitable for the three-machine demonstration. SQLite has a single writer and needs deployment-specific load and retention planning at larger scale. MQTT QoS 1 and UUID deduplication support broker restart and reconnect. This system gives recommendations and has no physical actuation path.

