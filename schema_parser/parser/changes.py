"""Change detection via `find -newermt` and a last-processed-time checkpoint file."""

from __future__ import annotations

import os
import shutil
import subprocess
from datetime import datetime, timedelta, timezone
from pathlib import Path

from ._io import atomic_write_text

CHECKPOINT_FILE = "_last_processed_time"
# find compares whole seconds only (a file modified at hh:mm:30.5 is NOT newer than
# hh:mm:30), so we look back a little before the checkpoint. Files picked up twice
# are filtered by their sha256 and are not reparsed.
LOOKBACK = timedelta(seconds=2)

# Prefer the system find: an interactive shell may alias `find` to another tool.
FIND = "/usr/bin/find" if os.path.exists("/usr/bin/find") else (shutil.which("find") or "find")


class Checkpoint:
    """Plain-text file holding the start time (UTC, ISO-8601) of the last completed run."""

    def __init__(self, registry_dir: Path):
        self.path = registry_dir / CHECKPOINT_FILE

    def read(self) -> datetime | None:
        if not self.path.exists():
            return None
        text = self.path.read_text(encoding="utf-8").strip()
        return datetime.fromisoformat(text) if text else None

    def write(self, when: datetime) -> None:
        atomic_write_text(self.path, when.astimezone(timezone.utc).isoformat(timespec="seconds") + "\n")


def find_modified_since(input_dir: Path, since: datetime) -> set[str]:
    """Run `find <input_dir> -type f -newermt '<since - lookback>'`; return paths relative to input_dir."""
    cutoff = (since - LOOKBACK).astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")
    root = str(input_dir)
    proc = subprocess.run(
        [FIND, root, "-type", "f", "-newermt", cutoff],
        capture_output=True,
        text=True,
        check=True,
        env={**os.environ, "TZ": "UTC"},  # interpret the cutoff as UTC
    )
    prefix = root.rstrip("/") + "/"
    return {line[len(prefix):] for line in proc.stdout.splitlines() if line.startswith(prefix)}
