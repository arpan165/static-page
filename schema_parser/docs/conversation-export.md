# schema_parser: working session export

**Date:** 27 Nov 2026
**Participants:** Arpan Samariya and Claude Code (an AI coding assistant)
**Repository:** `static-page` (GitHub `arpan165/static-page`), folder `schema_parser/`

This is a chronological record of the session. It gives each request as it was made, followed by a summary of what was decided and built.

---

## Summary

- **What was built:** a Python file-parsing pipeline, using the standard library only. It reads JSON files in different schemas from `input/schema=<name>/customer_id=<id>/*.json` and writes one unified output format, partitioned by `customer_id`.
- **Schemas:** it keeps a schema registry for each source folder, plus a "global" schema that adds fields automatically and stays backward compatible.
- **v0** (commit `bf63521`, tag `v0`) is pushed to GitHub.
- **Since v0** (not yet committed):
  - each run picks its files with `find -newermt '<last processed time>'`;
  - deletes are handled;
  - a cron job runs the pipeline every 2 minutes.
- **Production work:** a plan for a production-scale version was drafted (§6). It has not been approved or implemented.
- **Tests:** 13 unit tests, all passing.

---

## 1. Initial request: build the parser

> Create a file parsing system in local repository, which processes different types of schemas and give consistent output in a single format partitioned by customer_id.
> Input: `schema=<>/customer_id=*/*.json`
> - Keep `file_id` in each record as the relative file path with extension.
> - Keep a schema registry for each file_id and use it to parse newly added files. Each file path has the same schema and all files in it can be parsed with it.
> - Maintain a super global schema that is updated whenever a new schema is sensed.
> - Final output schema can auto evolve with backward compatibility, partitioned by customer_id. Each record is uniquely identified by customer_id + file_id.
> - Use the local filesystem for reading, a separate folder for output, and another folder for the schema registry.

**Decisions agreed before building:**

| Question | Decision |
|---|---|
| Language and output format | Python (standard library only) + JSONL |
| What the schema registry is keyed by | One entry per `schema=<name>` folder |
| Where it lives | New subfolder `schema_parser/` |
| Type conflicts between schemas | **Every key and subkey becomes a string** in the output; nested objects are flattened to dot paths |

**What was built:**

```
schema_parser/
  parser/      discovery, flatten, registry, global_schema, writer, state, pipeline, cli
  input/       sample data: 3 schemas (users, orders, events), 2 customers
  output/      customer_id=<id>/data.jsonl
  schema_registry/
    schemas/<name>.json      versioned field list per source schema
    global_schema.json       union of all fields, with version history
    _state.json              processed files (sha256, modification time)
  tests/
```

**Output format.** Each line is one record:
- First, the fixed columns `customer_id`, `file_id`, `record_index`, `schema_name`, `schema_version`, `global_schema_version` and `ingested_at`.
- Then every field from the global schema, as a string or null.
- Nested keys are flattened, e.g. `address.geo.lat`.
- Arrays become JSON strings.
- If the payload has its own `customer_id`, it is kept as `src.customer_id`, and the value from the folder path wins. For example, an order whose payload says `"customer_id": "legacy-77"` produces `"src.customer_id": "legacy-77"` in `customer_id=c001`.

**How schemas evolve:**
1. **New schema folder.** The first file registers version 1 of that schema.
2. **New field in a later file.** That schema gets a new version that only adds fields.
3. **Global schema.** The new field is added to the global schema and its version goes up.
4. **Older rows.** All existing output is rewritten so older rows hold `null` for the new field.

**Choices made during the build:**
- **Several records in one file:** when a file holds several records, `record_index` tells them apart.
- **Customer ID:** the value from the folder path overrides any value in the payload.
- **Rewrites:** a new field causes a full rewrite of the output, which was flagged as a scaling concern.

---

## 2. "Reparse the directories"

- **What happened:** the first run found no changes, because every file's hash matched the last run.
- **Added:** a `--full` flag, which forces every file to be reparsed: `python3 -m parser.cli run --full`.

---

## 3. "Reparse the directories, list changes"

- **Result:** I compared the output and registry before and after a run, and nothing had changed.
- **Explanation:** Arpan had edited two input files, `orders_2026_11.json` (`amount` 99 → 99999) and `user_001.json` (name → "Asha Jain").

---

## 4. "Files were changed manually but the run shows no changes; check the change time; store it along with the hash"

**Investigation.** The file modification times show what happened:
- The edits were saved at 11:01:02 and 11:01:04 UTC.
- The forced `--full` run started at 11:01:12 UTC, 8–10 seconds later, so it had already picked them up.
- Later runs correctly found nothing new, but they never said which files had been parsed.

**Changes made:**
- **State:** `_state.json` now stores `modified_at` (in UTC) and `size` for each file, alongside its hash.
- **Change list:** every run lists its changes:
  - `added`
  - `modified`: the content changed, so the file is reparsed
  - `removed`
  - `touched`: the time changed but the content didn't, so the file is not reparsed
  - `reparsed`: used `--full`
- **What decides a reparse:** the hash, not the time.

---

## 5. Commands to run everything

```bash
cd schema_parser
python3 -m parser.cli run -v          # incremental run
python3 -m parser.cli run --full -v   # reparse every file
python3 -m unittest discover tests    # tests
```

---

## 6. Production plan: bottleneck analysis (drafted, not approved)

> Optimise for production. Identify bottlenecks given: a generic output format; documents added, updated and deleted at any time; periodic pickup; new folders and formats (e.g. XML) with no code changes; huge volume; minimal lag. List what is covered and what can be improved. Plan 2 solutions: one local, one event-driven.

**Decisions:**
- **Event-driven stack:** Kafka + MinIO.
- **Output shape:** keep wide columns.
- **Dependencies:** standard library only for the local solution; client libraries are allowed for the event-driven one.

**Covered today:**
- new documents;
- updates (by hash);
- deletes (by comparing against the last run);
- new JSON folders picked up with no code changes.

**Not covered:**
- scheduled runs;
- formats other than JSON;
- scale and low lag.

**Main bottlenecks found:**
1. **Rewrites:** every change rewrites a customer's whole output partition, and a new field rewrites *all* output.
2. **Hashing:** every run reads and hashes every file.
3. **State storage:** state, registry and global schema are single JSON files, rewritten whole, with no transactions.
4. **Batching:** runs are single-threaded, and the whole batch is held in memory until the end.
5. **Memory:** whole files are loaded into memory, with no streaming parser.
6. **Concurrency:** nothing stops two runs from overlapping.
7. **Partial files:** a file that is still being written can be picked up.
8. **Retries:** files that always fail are retried forever.
9. **Observability:** there are no lag or failure metrics.

**Proposed designs.** Both share one refactored core:
- pluggable readers (JSON, XML, CSV) with an optional per-folder `_source.json`;
- one output file per input document;
- a background job that backfills new columns.

| | Solution 1: local | Solution 2: event-driven |
|---|---|---|
| Change detection | Directory scan of file metadata + settle time before pickup | MinIO bucket notifications → Kafka |
| State | SQLite (WAL mode) | Postgres |
| Workers | Process pool, with a lock | Kafka consumer group, scaled out |
| Failures | Retry with backoff, then quarantine | Retry, then dead-letter topic |
| Missed changes | Periodic full reconcile | Reconciler compares the bucket listing with the catalog |
| Lag | About the scan interval (seconds) | Sub-second to seconds |

---

## 7. v0 pushed to Git

- **State of the repository:** v0 had already been committed and pushed as `bf63521`, "Add a local todo tracker and a schema parser".
- **Tag:** the `v0` tag is on GitHub.
- **Action taken:** none was needed.

---

## 8. Checkpoint file + `find -newermt` + cron every 2 minutes

> 1. Store the last processed time in a local file; use `find . -type f -newermt '<last processed time>'` to get eligible files for the run; for deletes, remove the data from the output file.
> 2. Schedule a cron job every 2 minutes locally that runs the pipeline.

### How a run picks its files

1. **Checkpoint file.** `schema_registry/_last_processed_time` holds the start time (UTC) of the last completed run.
2. **Find modified files.** The run uses `find input -type f -newermt '<checkpoint − 2s>'` with `TZ=UTC`.
3. **List file names.** This list is used to spot new files and deleted files.
4. **Pick eligible files.** A file is eligible if any of these is true:
   - `find` returned it;
   - it is new, even with an old modification time (e.g. after `mv`);
   - it failed last time.
5. **Reparse on hash change.** Only eligible files whose hash changed are reparsed.
6. **Handle deletes.** Rows for deleted files are removed from `output/customer_id=<id>/data.jsonl`.
7. **Advance the checkpoint.** This run's *start* time is written to the checkpoint, so edits made during a run are caught by the next one.

### Findings while testing `find`

- **Two different `find` tools:** the interactive shell's `find` was `bfs`, but cron uses the system `/usr/bin/find`, so the code calls `/usr/bin/find` by absolute path.
- **Timestamp format:** `/usr/bin/find` doesn't accept ISO timestamps with a `Z` or offset. The code therefore passes `YYYY-MM-DD HH:MM:SS` with `TZ=UTC`.
- **Whole seconds only:** `find` compares whole seconds. A file modified at `:30.5` is *not* newer than `:30`. The 2-second look-back covers this, and any duplicate pick-ups are filtered by the hash.
- **Known limitation:** an *existing* file replaced in place with an older modification time is not detected, e.g. by `cp -p`. Run `--full` occasionally to reconcile.

### Cron

- **Wrapper script:** `bin/run_pipeline.sh` runs one pass and appends its output to `logs/pipeline.log`.
- **Lock:** a lock file skips a run if the previous one is still going.
- **Crontab entry:**
  ```
  */2 * * * * /Users/arpansamariya/repos/schema_parser/bin/run_pipeline.sh  # schema_parser pipeline
  ```
- **Verified:** it ran on schedule at 11:24, 11:26, 11:28 and 11:30 UTC. The 11:26 run picked up a manual edit to `user_003.json` (name → "Chen Shukla") as `modified`. It recorded `user_002.json` as `touched`: saved, but the content was unchanged.

### Tests

The suite now has 13 tests. They cover:
- the checkpoint file;
- eligibility via `find`;
- new files with an old modification time;
- deletes removing output rows;
- retrying a failed update to an existing file;
- the earlier cases: schema evolution, upserts, invalid JSON, NDJSON, and partitions.

All pass.

---

## 9. Current input data (pretty-printed)

| File | Records | Notes |
|---|---|---|
| `schema=events/customer_id=c002/events.json` | 2 | NDJSON: `event`, `ts`, `meta.ip`, `duration_s` |
| `schema=orders/customer_id=c001/orders_2026_11.json` | 2 | `amount` 125000 and 99999; second order carries `customer_id: legacy-77` → `src.customer_id` |
| `schema=users/customer_id=c001/user_001.json` | 1 | Asha Jain |
| `schema=users/customer_id=c002/user_002.json` | 1 | Ben Thakur ji |
| `schema=users/customer_id=c002/user_003.json` | 1 | Chen Shukla; adds `email` and `address.geo.*`, which is what produced `users` schema v2 |

The output matches every input value.

---

## Open items

- **Commit:** commit and push the checkpoint and cron changes as v1.
- **Production plan:** review §6 and approve one of the two solutions.
- **Typo file:** `CALUDE.md` in the repo root is empty and looks like a typo of `CLAUDE.md`.

## Quick reference

```bash
cd schema_parser
python3 -m parser.cli run -v                 # incremental run (uses _last_processed_time)
python3 -m parser.cli run --full -v          # reparse everything
tail -f logs/pipeline.log                    # watch the cron runs
crontab -l | grep -v 'schema_parser pipeline' | crontab -   # remove the cron job
python3 -m unittest discover tests
```
