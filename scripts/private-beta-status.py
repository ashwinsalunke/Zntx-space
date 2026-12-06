"""Print a restricted, operator-only health report for the private beta stack."""

import argparse
from collections import Counter
from datetime import datetime, timezone
import json
from pathlib import Path
import re
from subprocess import PIPE, DEVNULL, CalledProcessError, TimeoutExpired, run


OPERATIONS = """
import os
from urllib.request import Request, urlopen
request = Request('http://127.0.0.1:5180/internal/v1/beta/operations',
    headers={'Authorization': 'Bearer ' + os.environ['SCRAPETX_INTERNAL_TOKEN']})
with urlopen(request, timeout=10) as response:
    print(response.read(65536).decode('utf-8'))
"""
PROVIDER_EVENTS = {"provider_rejected", "provider_timeout", "provider_unavailable",
                   "beta_email_busy", "beta_email_unavailable", "beta_verification_unavailable"}
CONTAINER_STATE = ('{"service":{{json (index .Config.Labels "com.docker.compose.service")}},'
                   '"state":{{json .State.Status}},"health":{{if .State.Health}}{{json .State.Health.Status}}{{else}}null{{end}},'
                   '"restarts":{{.RestartCount}},"oomKilled":{{.State.OOMKilled}}}')
SHA256 = re.compile(r"[a-f0-9]{64}\Z")


def execute(*command):
    return run(command, check=True, stdout=PIPE, stderr=DEVNULL, text=True, timeout=25).stdout


def log_totals(lines):
    events = Counter()
    for line in lines.splitlines():
        try:
            value = json.loads(line)
        except ValueError:
            continue
        if not isinstance(value, dict):
            continue
        event, status = value.get("event"), value.get("status")
        if event == "api_request" and type(status) is int:
            if 500 <= status <= 599:
                events["api_5xx"] += 1
            if status == 429:
                events["api_429"] += 1
        elif isinstance(event, str) and event in PROVIDER_EVENTS:
            events[event] += 1
    return dict(events)


def backup_status(path, max_age_hours, now):
    if path is None:
        return {"state": "unconfigured"}
    try:
        with path.open() as handle:
            manifest = json.loads(handle.read(16384))
        if (not isinstance(manifest, dict) or manifest.get("version") != 1
                or not all(isinstance(manifest.get(key), str) and SHA256.fullmatch(manifest[key])
                           for key in ("databaseSha256", "workspaceSha256"))):
            return {"state": "invalid"}
        timestamp = datetime.fromisoformat(manifest["capturedAt"])
        age = (now - timestamp).total_seconds() / 3600
        if age < -1:
            return {"state": "invalid"}
        return {"state": "fresh" if age <= max_age_hours else "stale", "ageHours": round(age, 2)}
    except (OSError, ValueError, TypeError, KeyError):
        return {"state": "unavailable"}


def report(env_file, project, since_minutes, backup, max_age_hours):
    compose = ("docker", "compose", "--env-file", str(env_file), "-p", project, "-f", "compose.private-beta.yaml")
    now = datetime.now(timezone.utc)
    result = {"at": now.isoformat(timespec="seconds"),
              "backup": backup_status(backup, max_age_hours, now)}
    try:
        ids = execute(*compose, "ps", "-aq").split()
        states = execute("docker", "inspect", "--format", CONTAINER_STATE, *ids).splitlines() if ids else []
        result["containers"] = [json.loads(row) for row in states]
        resources = execute("docker", "stats", "--no-stream", "--format", "{{json .}}", *ids).splitlines() if ids else []
        result["resources"] = [{key: item[key] for key in ("Name", "CPUPerc", "MemUsage", "PIDs")}
                               for item in map(json.loads, resources)]
    except (OSError, CalledProcessError, TimeoutExpired, ValueError, KeyError):
        result["containers"] = []
        result["resources"] = []

    try:
        text = execute(*compose, "logs", "--no-color", "--no-log-prefix", "--since",
                       f"{since_minutes}m", "--tail", "2000", "backend")
        result["recentEvents"] = log_totals(text)
    except (OSError, CalledProcessError, TimeoutExpired):
        result["recentEvents"] = None

    try:
        result["operations"] = json.loads(execute(*compose, "exec", "-T", "backend", "python", "-c", OPERATIONS))
    except (OSError, CalledProcessError, TimeoutExpired, ValueError):
        result["operations"] = None
    return result


def healthy(snapshot, backup_required):
    operations = snapshot["operations"]
    if not operations or snapshot["recentEvents"] is None:
        return False
    health = operations["health"]
    return (
        {item["service"] for item in snapshot["containers"] if item["state"] == "running"
         and item["health"] in {"healthy", None}} == {"edge", "backend", "legacy", "scientific-service"}
        and all(health[key] for key in ("database", "scientific", "compatibility"))
        and health["freeBytes"] >= operations["freeFloorBytes"]
        and all(item is not None for item in operations["queues"].values())
        and (not backup_required or snapshot["backup"]["state"] == "fresh")
    )


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--env-file", type=Path, default=Path(".env.beta-compose"))
    parser.add_argument("--project", default="scrapetx-beta")
    parser.add_argument("--since-minutes", type=int, choices=range(1, 61), metavar="1–60", default=15)
    parser.add_argument("--backup-manifest", type=Path)
    parser.add_argument("--max-backup-age-hours", type=int, choices=range(1, 169), metavar="1–168", default=26)
    args = parser.parse_args()
    snapshot = report(args.env_file, args.project, args.since_minutes, args.backup_manifest, args.max_backup_age_hours)
    snapshot["ok"] = healthy(snapshot, args.backup_manifest is not None)
    print(json.dumps(snapshot, indent=2))
    return 0 if snapshot["ok"] else 1


if __name__ == "__main__":
    raise SystemExit(main())
