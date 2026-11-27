"""Find input files and load their records."""

from __future__ import annotations

import hashlib
import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any

FILE_GLOB = "schema=*/customer_id=*/*.json"


@dataclass(frozen=True)
class SourceFile:
    path: Path
    file_id: str  # path relative to the input root, with extension, POSIX separators
    schema_name: str
    customer_id: str


def parse_file_id(file_id: str) -> tuple[str, str]:
    """'schema=users/customer_id=c1/a.json' -> ('users', 'c1')."""
    parts = file_id.split("/")
    if len(parts) != 3 or not parts[0].startswith("schema=") or not parts[1].startswith("customer_id="):
        raise ValueError(f"unexpected file_id layout: {file_id}")
    return parts[0][len("schema="):], parts[1][len("customer_id="):]


def discover(input_dir: Path) -> list[SourceFile]:
    files = []
    for path in sorted(input_dir.glob(FILE_GLOB)):
        if not path.is_file():
            continue
        file_id = path.relative_to(input_dir).as_posix()
        schema_name, customer_id = parse_file_id(file_id)
        if not schema_name or not customer_id:
            continue
        files.append(SourceFile(path, file_id, schema_name, customer_id))
    return files


def sha256_of(path: Path) -> str:
    return hashlib.sha256(path.read_bytes()).hexdigest()


def _as_record(item: Any) -> dict[str, Any]:
    return item if isinstance(item, dict) else {"value": item}


def load_records(path: Path) -> list[dict[str, Any]]:
    """A JSON object -> 1 record; a JSON array -> 1 record per element; else NDJSON."""
    text = path.read_text(encoding="utf-8")
    try:
        data = json.loads(text)
    except json.JSONDecodeError as whole_err:
        lines = [ln for ln in text.splitlines() if ln.strip()]
        if len(lines) < 2:
            raise ValueError(f"invalid JSON: {whole_err}") from whole_err
        try:
            return [_as_record(json.loads(ln)) for ln in lines]
        except json.JSONDecodeError as line_err:
            raise ValueError(f"invalid JSON / NDJSON: {line_err}") from line_err
    if isinstance(data, list):
        return [_as_record(item) for item in data]
    return [_as_record(data)]
