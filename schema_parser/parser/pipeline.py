"""Orchestration: discover -> load -> flatten -> registry/global schema -> write."""

from __future__ import annotations

import logging
from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timezone
from pathlib import Path

from .changes import Checkpoint, find_modified_since
from .discovery import discover, load_records, parse_file_id, sha256_of
from .flatten import flatten
from .global_schema import GlobalSchema
from .registry import SchemaRegistry
from .state import State
from .writer import RESERVED_SET, PartitionWriter

log = logging.getLogger(__name__)


@dataclass
class RunReport:
    processed: list[str] = field(default_factory=list)
    skipped: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)
    failed: dict[str, str] = field(default_factory=dict)
    new_global_fields: list[str] = field(default_factory=list)
    global_version: int = 0
    partitions_written: list[str] = field(default_factory=list)
    # One entry per input file that differs from the last run:
    # {"file_id", "change": added|modified|removed|touched|reparsed, "modified_at", "previous_modified_at"}
    # touched  = mtime changed but content (sha256) is identical -> not reparsed
    # reparsed = unchanged file reparsed because of --full
    changes: list[dict] = field(default_factory=list)
    since: datetime | None = None          # last processed time used for this run
    eligible: list[str] = field(default_factory=list)  # files that passed the find/new/retry filter
    checkpoint: str | None = None          # last processed time written by this run


def _mtime_iso(path: Path) -> str:
    """File modification time as an ISO-8601 UTC string (microsecond precision)."""
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).isoformat(timespec="microseconds")


def _rename_reserved(record: dict[str, str | None]) -> dict[str, str | None]:
    """Keep payload fields that clash with reserved output columns as `src.<name>`."""
    return {(f"src.{k}" if k in RESERVED_SET else k): v for k, v in record.items()}


def _ordered_fields(records: list[dict]) -> list[str]:
    seen: dict[str, None] = {}
    for rec in records:
        for k in rec:
            seen.setdefault(k)
    return list(seen)


def run(
    input_dir: Path,
    output_dir: Path,
    registry_dir: Path,
    now: str | None = None,
    full: bool = False,
) -> RunReport:
    """Parse new/changed files. With full=True, reparse every file regardless of its hash."""
    input_dir, output_dir, registry_dir = Path(input_dir), Path(output_dir), Path(registry_dir)
    now = now or datetime.now(timezone.utc).isoformat(timespec="seconds")

    registry = SchemaRegistry(registry_dir)
    global_schema = GlobalSchema(registry_dir)
    state = State(registry_dir)
    writer = PartitionWriter(output_dir)
    report = RunReport()
    start_version = global_schema.version

    # customer_id -> {file_id: rows}; an empty list means "delete rows for this file".
    pending: dict[str, dict[str, list[dict]]] = defaultdict(dict)
    new_state: dict[str, dict] = {}
    state_dirty = False

    run_started = datetime.now(timezone.utc)
    checkpoint = Checkpoint(registry_dir)
    report.since = None if full else checkpoint.read()

    # Listing (names only) is needed to find new and deleted files.
    sources = discover(input_dir)
    present = {s.file_id for s in sources}

    # Files modified since the last run: `find input -type f -newermt '<last processed time>'`.
    # None means "consider every file" (first run, or --full).
    modified = find_modified_since(input_dir, report.since) if report.since else None

    for src in sources:
        prev = state.files.get(src.file_id)
        eligible = (
            modified is None
            or prev is None                     # new file (also catches moved-in files with an old mtime)
            or prev.get("needs_retry")          # failed last time
            or src.file_id in modified          # modified since the last processed time
        )
        if not eligible:
            report.skipped.append(src.file_id)
            continue
        report.eligible.append(src.file_id)
        try:
            digest = sha256_of(src.path)
            modified_at = _mtime_iso(src.path)
            prev_mtime = prev.get("modified_at") if prev else None
            same_content = prev is not None and prev["sha256"] == digest
            if same_content and not full:
                report.skipped.append(src.file_id)
                if prev_mtime != modified_at:
                    # Saved/touched without a content change: record the new time only.
                    prev["modified_at"] = modified_at
                    state_dirty = True
                    if prev_mtime is not None:
                        report.changes.append(
                            {"file_id": src.file_id, "change": "touched",
                             "modified_at": modified_at, "previous_modified_at": prev_mtime}
                        )
                continue
            change = "added" if prev is None else ("reparsed" if same_content else "modified")
            records = [_rename_reserved(flatten(r)) for r in load_records(src.path)]
        except (OSError, ValueError, UnicodeDecodeError) as exc:
            log.error("skipping %s: %s", src.file_id, exc)
            report.failed[src.file_id] = str(exc)
            if prev is not None:
                # Keep the old output rows, but retry this file on the next run even
                # though its mtime will then be older than the checkpoint.
                prev["needs_retry"] = True
                prev["last_error"] = str(exc)
                state_dirty = True
            continue

        fields = _ordered_fields(records)
        schema_version, _ = registry.resolve(src.schema_name, fields, src.file_id, now)
        schema_fields = registry.current_fields(src.schema_name)
        report.new_global_fields += global_schema.merge(schema_fields, src.schema_name, src.file_id, now)

        rows = []
        for idx, rec in enumerate(records):
            row = {f: rec.get(f) for f in schema_fields}  # parse via registered schema
            row.update(
                customer_id=src.customer_id,
                file_id=src.file_id,
                record_index=idx,
                schema_name=src.schema_name,
                schema_version=schema_version,
                global_schema_version=global_schema.version,
                ingested_at=now,
            )
            rows.append(row)

        pending[src.customer_id][src.file_id] = rows
        new_state[src.file_id] = {
            "sha256": digest,
            "modified_at": modified_at,
            "size": src.path.stat().st_size,
            "schema_name": src.schema_name,
            "customer_id": src.customer_id,
            "schema_version": schema_version,
            "records": len(rows),
            "processed_at": now,
        }
        report.processed.append(src.file_id)
        report.changes.append(
            {"file_id": src.file_id, "change": change,
             "modified_at": modified_at, "previous_modified_at": prev_mtime}
        )
        log.info("parsed %s (%d records, %s v%d)", src.file_id, len(rows), src.schema_name, schema_version)

    # Input files that disappeared since the last run: remove their rows.
    for file_id in [f for f in state.files if f not in present]:
        _, customer_id = parse_file_id(file_id)
        pending[customer_id][file_id] = []
        report.removed.append(file_id)
        report.changes.append(
            {"file_id": file_id, "change": "removed",
             "modified_at": None, "previous_modified_at": state.files[file_id].get("modified_at")}
        )

    columns = global_schema.columns()
    targets = set(pending)
    if global_schema.version != start_version:
        # Schema evolved: re-project every partition so all rows share the full column set.
        targets |= set(writer.partitions())

    # Write order: partitions -> registries -> global schema -> state (state last,
    # so a crash before it only causes reprocessing, never lost data).
    for customer_id in sorted(targets):
        writer.write_partition(customer_id, pending.get(customer_id, {}), columns)
        report.partitions_written.append(customer_id)
    registry.save()
    global_schema.save()
    for file_id in report.removed:
        state.files.pop(file_id, None)
    state.files.update(new_state)
    if report.processed or report.removed or state_dirty or not state.path.exists():
        state.save()
    # Checkpoint last, and use the run's *start* time so files modified while this
    # run was in progress are picked up next time.
    checkpoint.write(run_started)
    report.checkpoint = run_started.isoformat(timespec="seconds")

    report.global_version = global_schema.version
    return report
