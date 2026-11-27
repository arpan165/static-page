"""Super-global schema: the add-only union of every field seen in any schema."""

from __future__ import annotations

from pathlib import Path

from ._io import atomic_write_json, read_json


class GlobalSchema:
    def __init__(self, registry_dir: Path):
        self.path = registry_dir / "global_schema.json"
        self.data = read_json(self.path, {"version": 0, "fields": {}, "history": []})
        self._dirty = False

    @property
    def version(self) -> int:
        return self.data["version"]

    def columns(self) -> list[str]:
        """Data columns in the order they were first added (stable across runs)."""
        return list(self.data["fields"])

    def merge(self, fields: list[str], schema_name: str, file_id: str, now: str) -> list[str]:
        """Add unseen fields (bumping the version) and record schema provenance."""
        known = self.data["fields"]
        added = [f for f in fields if f not in known]
        if added:
            self.data["version"] += 1
            for f in added:
                known[f] = {"type": "string", "added_in_version": self.version, "sources": []}
            self.data["history"].append(
                {
                    "version": self.version,
                    "added_fields": added,
                    "triggered_by_schema": schema_name,
                    "triggered_by_file_id": file_id,
                    "at": now,
                }
            )
            self._dirty = True
        for f in fields:
            sources = known[f]["sources"]
            if schema_name not in sources:
                sources.append(schema_name)
                sources.sort()
                self._dirty = True
        return added

    def save(self) -> None:
        if self._dirty:
            atomic_write_json(self.path, self.data)
            self._dirty = False
