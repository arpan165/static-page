"""Command line entry point: `python3 -m parser.cli run` from the schema_parser/ folder."""

from __future__ import annotations

import argparse
import fcntl
import json
import logging
import sys
from pathlib import Path

from .pipeline import run

BASE = Path(__file__).resolve().parent.parent


def main(argv: list[str] | None = None) -> int:
    ap = argparse.ArgumentParser(prog="schema_parser")
    sub = ap.add_subparsers(dest="cmd", required=True)

    p_run = sub.add_parser("run", help="parse new/changed input files")
    p_run.add_argument("--input", type=Path, default=BASE / "input")
    p_run.add_argument("--output", type=Path, default=BASE / "output")
    p_run.add_argument("--registry", type=Path, default=BASE / "schema_registry")
    p_run.add_argument("-v", "--verbose", action="store_true")
    p_run.add_argument("--full", action="store_true", help="reparse every file, ignoring stored hashes")

    p_show = sub.add_parser("show-schema", help="print the global schema")
    p_show.add_argument("--registry", type=Path, default=BASE / "schema_registry")

    args = ap.parse_args(argv)

    if args.cmd == "show-schema":
        path = args.registry / "global_schema.json"
        print(path.read_text() if path.exists() else "no global schema yet")
        return 0

    logging.basicConfig(level=logging.INFO if args.verbose else logging.WARNING, format="%(levelname)s %(message)s")
    # One run at a time (cron fires every 2 min; a slow run must not overlap the next).
    args.registry.mkdir(parents=True, exist_ok=True)
    lock = open(args.registry / ".lock", "w")
    try:
        fcntl.flock(lock, fcntl.LOCK_EX | fcntl.LOCK_NB)
    except BlockingIOError:
        print("Another run is in progress; skipping this one.")
        return 0

    report = run(args.input, args.output, args.registry, full=args.full)
    since = report.since.isoformat(timespec="seconds") if report.since else "none (all files eligible)"
    print(f"Last processed time: {since} -> {len(report.eligible)} eligible file(s); "
          f"checkpoint now {report.checkpoint}")
    if report.changes:
        print("Changes since last run:")
        for ch in report.changes:
            when = ch["modified_at"] or "-"
            prev = f" (was {ch['previous_modified_at']})" if ch["previous_modified_at"] else ""
            print(f"  {ch['change']:<9} {ch['file_id']}  modified_at={when}{prev}")
    else:
        print("No changes since last run.")
    summary = {
        "changes": report.changes,
        "processed": len(report.processed),
        "eligible": len(report.eligible),
        "skipped_not_modified": len(report.skipped),
        "removed": report.removed,
        "failed": report.failed,
        "new_global_fields": report.new_global_fields,
        "global_schema_version": report.global_version,
        "partitions_written": report.partitions_written,
    }
    print(json.dumps(summary, indent=2))
    return 1 if report.failed else 0


if __name__ == "__main__":
    sys.exit(main())
