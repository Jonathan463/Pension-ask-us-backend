"""Private local setup and launcher. Never pass a Cloud token on the command line."""
import argparse
import getpass
import json
import os
from pathlib import Path
import secrets
import subprocess
import sys
import tempfile
from urllib.parse import urlsplit

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent.parent
PROFILE = HERE / "local-settings.json"
DEFAULTS = {
    "GRAFANA_STACK_URL": "", "GRAFANA_METRICS_URL": "", "GRAFANA_METRICS_USER": "",
    "GRAFANA_LOGS_URL": "", "GRAFANA_LOGS_USER": "", "GRAFANA_CLOUD_TOKEN": "",
    "PENSION_METRICS_TARGET": "127.0.0.1:8000", "PENSION_API_BASE_URL": "http://127.0.0.1:8000",
    "PENSION_FRONTEND_URL": "http://127.0.0.1:5173", "PENSION_OLLAMA_URL": "http://127.0.0.1:11434",
    "PENSION_ENVIRONMENT": "local", "PENSION_INSTANCE": "pension-local",
    "PENSION_BACKEND_LOG_PATH": "/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/logs/backend.log",
    "ALLOY_BINARY": "/Users/uhadmin/Documents/Codex/2026-11-16/i-x20/work/alloy/alloy-darwin-arm64",
}

def save(profile):
    handle, name = tempfile.mkstemp(prefix=".settings-", dir=HERE)
    try:
        with os.fdopen(handle, "w") as stream:
            json.dump(profile, stream, indent=2)
            stream.write("\n")
        os.replace(name, PROFILE)
    finally:
        if os.path.exists(name): os.unlink(name)


def load():
    if not PROFILE.exists():
        profile = dict(DEFAULTS, PENSION_ADMIN_API_KEY=secrets.token_urlsafe(32))
        save(profile)
    else:
        profile = dict(DEFAULTS, **json.loads(PROFILE.read_text()))
    if PROFILE.stat().st_mode & 0o077:
        raise ValueError("Private settings must have mode 600: chmod 600 local-settings.json")
    return profile


def validate_cloud(profile):
    required = ["GRAFANA_METRICS_URL", "GRAFANA_METRICS_USER", "GRAFANA_LOGS_URL", "GRAFANA_LOGS_USER", "GRAFANA_CLOUD_TOKEN"]
    missing = [key for key in required if not profile.get(key)]
    if missing: raise ValueError("Configure the Cloud fields locally first: " + ", ".join(missing))
    for key, suffix in [("GRAFANA_METRICS_URL", "/api/prom/push"), ("GRAFANA_LOGS_URL", "/loki/api/v1/push")]:
        parsed = urlsplit(profile[key])
        if parsed.scheme != "https" or not (parsed.hostname or "").endswith(".grafana.net") or parsed.username or parsed.password or parsed.query or parsed.port not in (None,443) or not parsed.path.endswith(suffix):
            raise ValueError(key + " must be the HTTPS write endpoint from your Grafana Cloud stack")
    if len(profile.get("PENSION_ADMIN_API_KEY", "")) < 32:
        raise ValueError("Backend admin key must have at least 32 characters")


def main():
    parser = argparse.ArgumentParser(__doc__)
    parser.add_argument("command", choices=["init", "configure", "validate", "run", "backend"])
    args = parser.parse_args()
    profile = load()
    if args.command == "init":
        print("Private local profile is ready. No Cloud token was created or transmitted.")
        return
    if args.command == "configure":
        if not sys.stdin.isatty():
            raise ValueError("Run configure in an interactive Terminal so the token can stay hidden")
        for key in ["GRAFANA_STACK_URL", "GRAFANA_METRICS_URL", "GRAFANA_METRICS_USER", "GRAFANA_LOGS_URL", "GRAFANA_LOGS_USER"]:
            value = input(key + " (blank keeps existing): ").strip()
            if value: profile[key] = value
        value = getpass.getpass("Grafana Cloud write token (hidden; blank keeps existing): ").strip()
        if value: profile["GRAFANA_CLOUD_TOKEN"] = value
        validate_cloud(profile)
        save(profile)
        print("Cloud connection saved privately. Nothing has been sent yet.")
        return
    env = os.environ.copy()
    env.update({k:str(v) for k,v in profile.items()})
    if args.command == "backend":
        if len(profile.get("PENSION_ADMIN_API_KEY", "")) < 32:
            raise ValueError("Backend admin key must have at least 32 characters")
        os.chdir(ROOT)
        os.execve(sys.executable, [sys.executable, "-u", "main.py", "serve", "--host", "127.0.0.1", "--port", "8000"], env)
    validate_cloud(profile)
    binary = Path(profile["ALLOY_BINARY"])
    if not binary.is_file(): raise ValueError("Install Alloy and set ALLOY_BINARY in the private profile")
    config = str(HERE / "config.alloy")
    if args.command == "validate":
        raise SystemExit(subprocess.call([str(binary), "validate", config], env=env))
    os.execve(str(binary), [str(binary), "run", "--server.http.listen-addr=127.0.0.1:12345", "--storage.path="+str(HERE / ".alloy-data"), config], env)

if __name__ == "__main__":
    try: main()
    except (ValueError, OSError, json.JSONDecodeError) as error:
        print("Setup error: " + str(error), file=sys.stderr)
        raise SystemExit(1)
