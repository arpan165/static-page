"""Partitioned JSONL output: output/customer_id=<id>/data.jsonl."""

from __future__ import annotations

import json
from pathlib import Path

from ._io import atomic_write_text

RESERVED_COLUMNS = [
    "customer_id",
    "file_id",
    "record_index",
    "schema_name",
    "schema_version",
    "global_schema_version",
    "ingested_at",
]
RESERVED_SET = frozenset(RESERVED_COLUMNS)
PARTITION_FILE = "data.jsonl"


class PartitionWriter:
    def __init__(self, output_dir: Path):
        self.output_dir = output_dir

    def partition_path(self, customer_id: str) -> Path:
        return self.output_dir / f"customer_id={customer_id}" / PARTITION_FILE

    def partitions(self) -> list[str]:
        prefix = "customer_id="
        return sorted(
            p.parent.name[len(prefix):]
            for p in self.output_dir.glob(f"{prefix}*/{PARTITION_FILE}")
        )

    def read(self, customer_id: str) -> list[dict]:
        path = self.partition_path(customer_id)
        if not path.exists():
            return []
        with path.open(encoding="utf-8") as fh:
            return [json.loads(line) for line in fh if line.strip()]

    @staticmethod
    def _project(row: dict, columns: list[str]) -> dict:
        return {c: row.get(c) for c in RESERVED_COLUMNS + columns}

    def write_partition(
        self,
        customer_id: str,
        replace: dict[str, list[dict]],
        columns: list[str],
    ) -> None:
        """Drop all rows whose file_id is in `replace`, append the new rows, and
        project every row onto the full current column set (missing -> null)."""
        kept = [r for r in self.read(customer_id) if r.get("file_id") not in replace]
        new_rows = [row for rows in replace.values() for row in rows]
        rows = sorted(kept + new_rows, key=lambda r: (r["file_id"], r["record_index"]))
        path = self.partition_path(customer_id)
        if not rows:
            if path.exists():
                path.unlink()
            return
        text = "".join(
            json.dumps(self._project(r, columns), ensure_ascii=False) + "\n" for r in rows
        )
        atomic_write_text(path, text)
