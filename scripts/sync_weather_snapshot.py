#!/usr/bin/env python3
"""Promote a deployed weather snapshot to the tracked repository copy.

Return 0 after writing the source file only when the incoming snapshot is
strictly newer. Return 3 for an older or identical snapshot. Invalid input
raises an error and stops the workflow instead of silently replacing data.
"""

import datetime as dt
import json
import sys
from pathlib import Path


def timestamp(payload):
    if not isinstance(payload, dict) or payload.get("sample"):
        raise ValueError("Expected a live weather snapshot object")
    value = payload.get("generated_at")
    if not isinstance(value, str):
        raise ValueError("Missing generated_at timestamp")
    instant = dt.datetime.fromisoformat(value.replace("Z", "+00:00"))
    if instant.tzinfo is None:
        raise ValueError("Snapshot timestamp lacks a timezone")
    return instant.astimezone(dt.timezone.utc)


def sync(incoming, tracked):
    next_bytes = incoming.read_bytes()
    new = json.loads(next_bytes)
    new_time = timestamp(new)
    now = dt.datetime.now(dt.timezone.utc)
    if new_time > now + dt.timedelta(minutes=2):
        raise ValueError("Incoming snapshot timestamp is in the future")

    if tracked.exists():
        old = json.loads(tracked.read_bytes())
        old_time = timestamp(old)
        if new_time <= old_time:
            print(f"Skipping old or unchanged snapshot: {new_time} <= {old_time}")
            return False

    tracked.write_bytes(next_bytes)
    print(f"Updated repository snapshot to {new_time.isoformat()}")
    return True


if __name__ == "__main__":
    if len(sys.argv) != 3:
        raise SystemExit("usage: sync_weather_snapshot.py INCOMING TRACKED")
    sys.exit(0 if sync(Path(sys.argv[1]), Path(sys.argv[2])) else 3)
