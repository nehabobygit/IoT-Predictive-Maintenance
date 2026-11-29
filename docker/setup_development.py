"""Create an isolated development TLS/MQTT setup on Windows or Linux."""
import argparse
import os
from pathlib import Path
import secrets
import shutil
import subprocess

ROOT = Path(__file__).resolve().parents[1]
ACL = """user maintenance_publisher
topic write factory/sensors
topic write factory/ai4i/replay

user maintenance_consumer
topic read factory/sensors
topic read factory/ai4i/replay
"""


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--directory", type=Path, default=Path.home() / "iot-maintenance-dev")
    parser.add_argument("--dashboard-port", type=int, default=5000)
    parser.add_argument("--mqtt-port", type=int, default=8883)
    args = parser.parse_args()
    folder = args.directory.resolve()
    if not all(1 <= port <= 65535 for port in (args.dashboard_port, args.mqtt_port)):
        parser.error("Ports must be between 1 and 65535.")
    if folder.exists() or "'" in str(folder) or "," in str(folder):
        parser.error("Choose a new runtime directory with no apostrophe or comma in its path.")
    subprocess.run(["docker", "info", "--format", "{{.OSType}}"], check=True, capture_output=True)
    openssl = shutil.which("openssl")
    if not openssl and os.name == "nt":
        candidate = Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "Git/usr/bin/openssl.exe"
        if candidate.is_file():
            openssl = str(candidate)
    if not openssl:
        parser.error("Install OpenSSL or Git for Windows before running development setup.")
    folder.mkdir(mode=0o700, parents=True, exist_ok=False)
    security = folder / "security"
    security.mkdir(mode=0o700)
    data = folder / "data"
    data.mkdir()
    publisher, consumer = secrets.token_hex(24), secrets.token_hex(24)
    subprocess.run([openssl, "req", "-x509", "-nodes", "-newkey", "rsa:2048", "-days", "365",
                    "-keyout", str(security / "server.key"), "-out", str(security / "server.crt"),
                    "-subj", "/CN=mqtt", "-addext", "subjectAltName=DNS:mqtt,DNS:localhost,IP:127.0.0.1"],
                   check=True, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    (security / "server.key").chmod(0o600)
    hashed = subprocess.run([
        "docker", "run", "--rm", "-i", "--entrypoint", "/bin/sh", "eclipse-mosquitto:2",
        "-ec", "umask 077; cat > /tmp/passwords; mosquitto_passwd -U /tmp/passwords >/dev/null; cat /tmp/passwords",
    ], input=f"maintenance_publisher:{publisher}\nmaintenance_consumer:{consumer}\n",
        capture_output=True, text=True, check=True).stdout
    if (len(hashed.splitlines()) != 2 or publisher in hashed or consumer in hashed
        or not all(":$" in line for line in hashed.splitlines())):
        raise RuntimeError("Mosquitto did not produce the expected password hashes.")
    (security / "project_passwords.txt").write_text(hashed, encoding="utf-8", newline="\n")
    (security / "project_passwords.txt").chmod(0o600)
    (security / "project_acl.txt").write_text(ACL, encoding="utf-8", newline="\n")
    shutil.copyfile(ROOT / "data" / "ai4i2020.csv", data / "ai4i2020.csv")
    fixture = ROOT / "data" / "SKAB-master" / "data" / "valve1" / "0.csv"
    if fixture.is_file():
        target = data / "SKAB-master" / "data" / "valve1" / fixture.name
        target.parent.mkdir(parents=True)
        shutil.copyfile(fixture, target)
    env_file = folder / ".env"
    env_file.write_text(
        f"MQTT_SECURITY_DIR='{security.as_posix()}'\nIOT_DATA_DIR='{data.as_posix()}'\n"
        f"DASHBOARD_HOST_PORT={args.dashboard_port}\nMQTT_HOST_PORT={args.mqtt_port}\n"
        f"MQTT_PUBLISHER_PASSWORD={publisher}\nMQTT_CONSUMER_PASSWORD={consumer}\n",
        encoding="utf-8", newline="\n")
    env_file.chmod(0o600)
    print(f"Created development configuration at {folder}")
    print(f"docker compose --env-file \"{env_file}\" up -d --build --wait")
    print(f"Dashboard: http://localhost:{args.dashboard_port}")


if __name__ == "__main__":
    main()
