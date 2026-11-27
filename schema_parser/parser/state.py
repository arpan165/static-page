"""Manifest of processed input files, used to make runs incremental."""

from __future__ import annotations

from pathlib import Path

from ._io import atomic_write_json, read_json


class State:
    def __init__(self, registry_dir: Path):
        self.path = registry_dir / "_state.json"
        self.data = read_json(self.path, {"files": {}})

    @property
    def files(self) -> dict[str, dict]:
        return self.data["files"]

    def is_unchanged(self, file_id: str, sha256: str) -> bool:
        entry = self.files.get(file_id)
        return entry is not None and entry["sha256"] == sha256

    def save(self) -> None:
        atomic_write_json(self.path, self.data)
