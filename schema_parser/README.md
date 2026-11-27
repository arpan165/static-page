# schema_parser

Parses JSON files that come in many schemas into one output format, partitioned by `customer_id`. As new fields appear, the output schema grows automatically and stays backward compatible. Uses the Python 3 standard library only.

## Folders

| Folder | Purpose |
| --- | --- |
| `input/schema=<name>/customer_id=<id>/*.json` | Source files. All files under one `schema=<name>` share a schema. |
| `output/customer_id=<id>/data.jsonl` | Unified output, one partition per customer. |
| `schema_registry/schemas/<name>.json` | Versioned field list for each source schema. |
| `schema_registry/global_schema.json` | Global schema: the union of every field from every schema, with version history. |
| `schema_registry/_state.json` | sha256 of each processed file, so runs are incremental. |

## Run

```bash
cd schema_parser
python3 -m parser.cli run            # add -v for per-file logs
python3 -m parser.cli run --full     # reparse every file, ignoring stored hashes
python3 -m parser.cli show-schema    # print the global schema
python3 -m unittest discover tests
```

`--input`, `--output` and `--registry` override the default folders. The exit code is 1 if any file failed to parse.

## Output format

Each line is one record. It starts with these reserved columns:

- `customer_id`: taken from the path.
- `file_id`: the path relative to `input/`, with its extension.
- `record_index`: position of the record inside its file.
- `schema_name` and `schema_version`: the registry version used to parse the record.
- `global_schema_version`: the global schema version when the record was ingested.
- `ingested_at`.

After those come every field in the global schema, in the order the fields were first seen.

- **Every value is a string or null.** Nested objects are flattened to dot paths (`address.geo.lat`). Arrays become JSON strings (`'["vip","beta"]'`). Booleans become `"true"`/`"false"`.
- A field missing from a record is `null`. This includes fields that come from other schemas.
- A payload field whose name collides with a reserved column is kept as `src.<name>`, for example `src.customer_id`.
- Rows are keyed by `customer_id + file_id`. When a file holds several records (a JSON array or NDJSON), `record_index` tells them apart.

## How schemas evolve

1. **First file of a new schema.** Its fields are inferred, and they're registered as version 1 of that schema.
2. **Later files.** They're parsed with the registered field list. Any unseen field creates a new version of that schema. Versions only ever add fields; none are removed.
3. **Global schema.** Every new field is added to the global schema, and the global version goes up. Fields are never removed or retyped, because every field is a string.
4. **Version bump.** When the global version changes during a run, every partition is rewritten. All rows then carry the full current column set, and older rows get `null` for the new columns.

## Incremental behavior

For each processed file, `_state.json` stores its `sha256`, its `modified_at` (the file's modification time, in UTC), its `size`, and its `processed_at`. Every run prints the files that changed since the last run, each with its new and previous `modified_at`:

- `added`: a new file.
- `modified`: the content (hash) changed; the file is reparsed.
- `removed`: the file was deleted; its rows are removed.
- `touched`: the modification time changed but the content did not; the new time is recorded but the file is not reparsed.
- `reparsed`: the content is unchanged but `--full` was used.


- **Unchanged files** (same sha256) are skipped.
- **Changed files** are reprocessed. Their rows are replaced, so they're never duplicated.
- **Deleted input files** have their rows removed.
- **Files that fail to parse** are logged and skipped. They're retried on the next run.

Every file is written through a temp file and then `os.replace`, in this order: partitions, then registries, then the global schema, then state last. A crash at any point only causes files to be reprocessed. It never loses data.
