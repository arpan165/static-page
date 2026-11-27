"""Per-schema registry: one versioned field list per `schema=<name>` folder."""

from __future__ import annotations

from pathlib import Path

from ._io import atomic_write_json, read_json


class SchemaRegistry:
    def __init__(self, registry_dir: Path):
        self.dir = registry_dir / "schemas"
        self._cache: dict[str, dict] = {}
        self._dirty: set[str] = set()

    def _path(self, name: str) -> Path:
        return self.dir / f"{name}.json"

    def get(self, name: str) -> dict | None:
        if name not in self._cache:
            entry = read_json(self._path(name), None)
            if entry is None:
                return None
            self._cache[name] = entry
        return self._cache[name]

    def current_fields(self, name: str) -> list[str]:
        entry = self.get(name)
        if entry is None:
            return []
        return entry["versions"][-1]["fields"]

    def resolve(self, name: str, fields: list[str], file_id: str, now: str) -> tuple[int, list[str]]:
        """Return (version to parse this file with, newly added fields).

        Registers v1 for an unseen schema; creates a new additive version when
        the file carries fields that the current version lacks.
        """
        entry = self.get(name)
        if entry is None:
            entry = {"schema_name": name, "current_version": 0, "versions": []}
            self._cache[name] = entry
            current: list[str] = []
        else:
            current = entry["versions"][-1]["fields"]

        known = set(current)
        added = [f for f in fields if f not in known]
        if added or not entry["versions"]:
            version = entry["current_version"] + 1
            entry["versions"].append(
                {
                    "version": version,
                    "fields": current + added,
                    "added_fields": added,
                    "created_at": now,
                    "source_file_id": file_id,
                }
            )
            entry["current_version"] = version
            self._dirty.add(name)
        return entry["current_version"], added

    def save(self) -> None:
        for name in sorted(self._dirty):
            atomic_write_json(self._path(name), self._cache[name])
        self._dirty.clear()
