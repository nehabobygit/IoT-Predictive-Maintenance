"""Optional, durable outgoing maintenance notifications."""
from contextlib import closing
from email.message import EmailMessage
import json
import os
import smtplib
import sqlite3
import ssl
import time
from urllib.request import Request, urlopen

SEVERITIES = {"MEDIUM", "HIGH"}


def channels():
    active = {}
    for channel, enabled in (
        ("email", os.getenv("SMTP_HOST")),
        ("telegram", os.getenv("TELEGRAM_BOT_TOKEN") and os.getenv("TELEGRAM_CHAT_ID")),
        ("webhook", os.getenv("MAINTENANCE_WEBHOOK_URL")),
    ):
        if enabled:
            default = "HIGH" if channel == "webhook" else "MEDIUM,HIGH"
            active[channel] = set(os.getenv(f"{channel.upper()}_ALERT_LEVELS", default).upper().split(",")) & SEVERITIES
    return active


def init(conn):
    conn.execute("""
        CREATE TABLE IF NOT EXISTS alert_acknowledgements (
            alert_id INTEGER PRIMARY KEY, operator TEXT NOT NULL, acknowledged_at TEXT NOT NULL
        )
    """)
    conn.execute("""
        CREATE TABLE IF NOT EXISTS alert_deliveries (
            id INTEGER PRIMARY KEY,
            alert_id INTEGER NOT NULL REFERENCES alerts(id),
            channel TEXT NOT NULL,
            status TEXT NOT NULL DEFAULT 'pending',
            attempts INTEGER NOT NULL DEFAULT 0,
            next_attempt REAL NOT NULL DEFAULT 0,
            detail TEXT,
            updated_at TEXT,
            UNIQUE(alert_id, channel)
        )
    """)
    conn.execute("CREATE INDEX IF NOT EXISTS delivery_pending ON alert_deliveries(status,next_attempt,id)")


def enqueue(cursor, alert_id, severity):
    for channel, levels in channels().items():
        if severity not in levels:
            continue
        cursor.execute("""
            INSERT OR IGNORE INTO alert_deliveries(alert_id, channel)
            SELECT a.id, ? FROM alerts a WHERE a.id=? AND NOT EXISTS (
                SELECT 1 FROM alert_deliveries d JOIN alerts p ON p.id=d.alert_id
                LEFT JOIN alert_acknowledgements k ON k.alert_id=p.id
                WHERE d.channel=? AND k.alert_id IS NULL AND p.asset_id=a.asset_id
                  AND p.source=a.source AND p.sensor=a.sensor AND p.severity=a.severity
                  AND p.category IS a.category
            )
        """, (channel, alert_id, channel))


def send(channel, alert):
    text = (f"{alert['severity']} maintenance alert for {alert['asset_id']}\n"
            f"Sensor: {alert['sensor']}\nObserved: {alert['reading']} {alert['unit']}\n"
            f"UTC: {alert['timestamp']}\nRecommendation: {alert['recommendation']}")
    if channel == "email":
        host = os.environ["SMTP_HOST"]
        mode = os.getenv("SMTP_TLS", "starttls").lower()
        local_plain = mode == "local-test" and host in ("localhost", "127.0.0.1", "::1")
        if mode not in ("starttls", "ssl") and not local_plain:
            raise ValueError("TLS is required for SMTP outside local tests.")
        message = EmailMessage()
        message["Subject"] = f"{alert['severity']} maintenance alert [{alert['asset_id']}]"
        message["From"] = os.environ["SMTP_FROM"]
        message["To"] = os.environ["SMTP_TO"]
        message.set_content(text)
        context = ssl.create_default_context(cafile=os.getenv("SMTP_CA_FILE"))
        port = int(os.getenv("SMTP_PORT", "465" if mode == "ssl" else "587"))
        session = smtplib.SMTP_SSL(host, port, timeout=8, context=context) if mode == "ssl" else smtplib.SMTP(host, port, timeout=8)
        with session as smtp:
            if mode == "starttls":
                smtp.starttls(context=context)
            if os.getenv("SMTP_USERNAME"):
                if local_plain:
                    raise ValueError("SMTP credentials require TLS.")
                smtp.login(os.environ["SMTP_USERNAME"], os.environ["SMTP_PASSWORD"])
            smtp.send_message(message)
        return
    if channel == "telegram":
        url = f"https://api.telegram.org/bot{os.environ['TELEGRAM_BOT_TOKEN']}/sendMessage"
        data = {"chat_id": os.environ["TELEGRAM_CHAT_ID"], "text": text}
        headers = {}
    else:
        url = os.environ["MAINTENANCE_WEBHOOK_URL"]
        if not url.startswith("https://"):
            raise ValueError("A maintenance webhook requires HTTPS.")
        data = {"content": text}
        headers = {}
        if os.getenv("MAINTENANCE_WEBHOOK_TOKEN"):
            headers["Authorization"] = "Bearer " + os.environ["MAINTENANCE_WEBHOOK_TOKEN"]
    request = Request(url, json.dumps(data).encode(), headers={**headers, "Content-Type": "application/json"})
    with urlopen(request, timeout=8) as response:
        if channel == "telegram" and not json.load(response).get("ok"):
            raise RuntimeError("Telegram declined the notification.")


def deliver_one(db_path, sender=send):
    now = time.time()
    with closing(sqlite3.connect(db_path)) as conn, conn:
        conn.row_factory = sqlite3.Row
        row = conn.execute("""
            SELECT d.id, d.channel, d.attempts, a.asset_id, a.sensor, a.reading, a.unit,
                   a.severity, a.timestamp, a.recommendation, k.alert_id AS acknowledged
            FROM alert_deliveries d JOIN alerts a ON a.id=d.alert_id
            LEFT JOIN alert_acknowledgements k ON k.alert_id=a.id
            WHERE d.status IN ('pending','retry') AND d.next_attempt<=?
            ORDER BY d.id LIMIT 1
        """, (now,)).fetchone()
        if row is None:
            return False
        attempts = row["attempts"]
        if row["acknowledged"]:
            state, detail = "cancelled", "Alert acknowledged before delivery"
        else:
            attempts += 1
            try:
                sender(row["channel"], row)
                state, detail = "delivered", None
            except (OSError, ValueError, KeyError, RuntimeError, smtplib.SMTPException) as error:
                state = "failed" if attempts >= 5 else "retry"
                detail = type(error).__name__
        conn.execute("""
            UPDATE alert_deliveries
            SET status=?, attempts=?, detail=?, next_attempt=?, updated_at=CURRENT_TIMESTAMP WHERE id=?
        """, (state, attempts, detail, now + 15 * 2**attempts, row["id"]))
    return True


def worker(db_path):
    while True:
        try:
            if deliver_one(db_path):
                continue
        except sqlite3.Error as error:
            print("Notification outbox database error:", type(error).__name__, flush=True)
        time.sleep(2)

