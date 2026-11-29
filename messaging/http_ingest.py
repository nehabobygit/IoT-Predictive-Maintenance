"""Optional authenticated HTTPS mirror of the local MQTT telemetry."""
import json
import os
import queue
import ssl
import threading
import time
from urllib.error import HTTPError
from urllib.parse import urlsplit
from urllib.request import HTTPSHandler, HTTPRedirectHandler, Request, build_opener


class NoRedirect(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class Mirror:
    def __init__(self, url, token, ca_file=None, *, allow_local_http=False):
        parsed = urlsplit(url)
        local = parsed.hostname in ("localhost", "127.0.0.1", "::1")
        if (not parsed.hostname or parsed.username or parsed.password or parsed.fragment
            or (parsed.scheme != "https" and not (parsed.scheme == "http" and local and allow_local_http))):
            raise ValueError("IOT_INGEST_URL must use HTTPS, except explicitly enabled loopback tests.")
        if len(token) < 24:
            raise ValueError("IOT_INGEST_TOKEN must contain at least 24 characters.")
        self.url, self.token = url, token
        self.opener = build_opener(NoRedirect(), HTTPSHandler(context=ssl.create_default_context(cafile=ca_file)))
        self.pending = queue.Queue(maxsize=120)

    def post(self, data):
        request = Request(self.url, json.dumps(data, allow_nan=False).encode(), headers={
            "Content-Type": "application/json", "Authorization": "Bearer " + self.token,
        }, method="POST")
        try:
            with self.opener.open(request, timeout=6) as response:
                return response.status
        except HTTPError as error:
            error.close()
            raise

    def submit(self, data):
        try:
            self.pending.put_nowait(data)
        except queue.Full:
            print("HTTP mirror queue full; MQTT event already published:", data["event_id"], flush=True)

    def start(self):
        threading.Thread(target=self._drain, daemon=True).start()
        return self

    def _drain(self):
        while True:
            data = self.pending.get()
            try:
                for attempt in range(5):
                    try:
                        self.post(data)
                        break
                    except (OSError, ValueError) as error:
                        permanent = isinstance(error, HTTPError) and 400 <= error.code < 500 and error.code != 429
                        if permanent or attempt == 4:
                            print("HTTP mirror delivery failed:", data["event_id"], type(error).__name__, flush=True)
                            break
                        time.sleep(2**attempt)
            finally:
                self.pending.task_done()


def configured_mirror():
    url = os.getenv("IOT_INGEST_URL")
    if not url:
        return None
    return Mirror(url, os.getenv("IOT_INGEST_TOKEN", ""), os.getenv("IOT_INGEST_CA_FILE"),
                  allow_local_http=os.getenv("IOT_INGEST_ALLOW_HTTP") == "1").start()
