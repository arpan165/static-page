import json
import sys
import tempfile
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))

from parser.flatten import flatten  # noqa: E402
from parser.pipeline import run  # noqa: E402
from parser.writer import RESERVED_COLUMNS  # noqa: E402


class FlattenTest(unittest.TestCase):
    def test_nested_and_types(self):
        out = flatten({"a": {"b": {"c": 1}}, "l": [1, {"x": 2}], "t": True, "f": 1.5, "n": None, "e": {}, "s": "hi"})
        self.assertEqual(
            out,
            {"a.b.c": "1", "l": '[1,{"x":2}]', "t": "true", "f": "1.5", "n": None, "e": "{}", "s": "hi"},
        )


class PipelineTest(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        root = Path(self.tmp.name)
        self.inp, self.out, self.reg = root / "input", root / "output", root / "schema_registry"
        self.inp.mkdir()

    def tearDown(self):
        self.tmp.cleanup()

    def put(self, rel, data):
        path = self.inp / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(data if isinstance(data, str) else json.dumps(data))
        return path

    def run_once(self):
        return run(self.inp, self.out, self.reg, now="2026-11-27T00:00:00+00:00")

    def rows(self, cid):
        path = self.out / f"customer_id={cid}" / "data.jsonl"
        return [json.loads(l) for l in path.read_text().splitlines()]

    def schema(self, name):
        return json.loads((self.reg / "schemas" / f"{name}.json").read_text())

    def global_schema(self):
        return json.loads((self.reg / "global_schema.json").read_text())

    def test_first_run_registers_schema_and_writes_strings(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1, "address": {"city": "X"}})
        r = self.run_once()
        self.assertEqual(r.processed, ["schema=users/customer_id=c1/a.json"])
        self.assertEqual(self.schema("users")["current_version"], 1)
        self.assertEqual(self.schema("users")["versions"][0]["fields"], ["id", "address.city"])
        self.assertEqual(self.global_schema()["version"], 1)
        [row] = self.rows("c1")
        self.assertEqual(row["file_id"], "schema=users/customer_id=c1/a.json")
        self.assertEqual(row["customer_id"], "c1")
        self.assertEqual(row["id"], "1")
        self.assertEqual(row["address.city"], "X")
        self.assertEqual(list(row)[: len(RESERVED_COLUMNS)], RESERVED_COLUMNS)

    def test_evolution_bumps_versions_and_backfills_old_rows(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1})
        self.run_once()
        self.put("schema=users/customer_id=c1/b.json", {"id": 2, "email": "e"})
        self.put("schema=orders/customer_id=c2/o.json", {"order_id": "o1"})
        r = self.run_once()
        self.assertEqual(r.skipped, ["schema=users/customer_id=c1/a.json"])
        self.assertEqual(self.schema("users")["current_version"], 2)
        self.assertEqual(self.schema("users")["versions"][1]["fields"], ["id", "email"])
        gs = self.global_schema()
        self.assertEqual(gs["version"], 3)
        self.assertEqual(list(gs["fields"]), ["id", "order_id", "email"])
        # All rows in every partition share the full, identical column set.
        c1, c2 = self.rows("c1"), self.rows("c2")
        cols = RESERVED_COLUMNS + ["id", "order_id", "email"]
        for row in c1 + c2:
            self.assertEqual(list(row), cols)
        a = next(r for r in c1 if r["file_id"].endswith("a.json"))
        self.assertIsNone(a["email"])
        self.assertIsNone(a["order_id"])
        self.assertEqual(c2[0]["id"], None)

    def test_rerun_is_noop(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1})
        self.run_once()
        before = (self.out / "customer_id=c1" / "data.jsonl").read_text()
        r = self.run_once()
        self.assertEqual(r.processed, [])
        self.assertEqual(r.partitions_written, [])
        self.assertEqual((self.out / "customer_id=c1" / "data.jsonl").read_text(), before)

    def test_modified_file_is_upserted(self):
        p = self.put("schema=users/customer_id=c1/a.json", [{"id": 1}, {"id": 2}])
        self.run_once()
        self.assertEqual(len(self.rows("c1")), 2)
        p.write_text(json.dumps({"id": 9}))
        self.run_once()
        rows = self.rows("c1")
        self.assertEqual([(r["file_id"], r["record_index"], r["id"]) for r in rows],
                         [("schema=users/customer_id=c1/a.json", 0, "9")])

    def test_partitions_per_customer_and_payload_customer_id_preserved(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1, "customer_id": "other"})
        self.put("schema=users/customer_id=c2/a.json", {"id": 2})
        self.run_once()
        [r1], [r2] = self.rows("c1"), self.rows("c2")
        self.assertEqual(r1["customer_id"], "c1")
        self.assertEqual(r1["src.customer_id"], "other")
        self.assertEqual(r2["customer_id"], "c2")
        self.assertIsNone(r2["src.customer_id"])

    def test_invalid_json_is_skipped_and_retried(self):
        self.put("schema=users/customer_id=c1/good.json", {"id": 1})
        bad = self.put("schema=users/customer_id=c1/bad.json", "{not json")
        r = self.run_once()
        self.assertIn("schema=users/customer_id=c1/bad.json", r.failed)
        self.assertEqual(len(self.rows("c1")), 1)
        bad.write_text(json.dumps({"id": 5}))
        r = self.run_once()
        self.assertEqual(r.processed, ["schema=users/customer_id=c1/bad.json"])
        self.assertEqual(len(self.rows("c1")), 2)

    def test_ndjson_and_deleted_file(self):
        p = self.put("schema=ev/customer_id=c1/e.json", '{"e": 1}\n{"e": 2, "x": true}\n')
        self.run_once()
        rows = self.rows("c1")
        self.assertEqual([(r["e"], r["x"]) for r in rows], [("1", None), ("2", "true")])
        p.unlink()
        r = self.run_once()
        self.assertEqual(r.removed, ["schema=ev/customer_id=c1/e.json"])
        self.assertFalse((self.out / "customer_id=c1" / "data.jsonl").exists())

    def set_mtime(self, path, offset_s):
        """Set mtime to now + offset (whole seconds) and return its ISO string as stored in state."""
        import os, time
        from datetime import datetime, timezone
        t = int(time.time()) + offset_s
        os.utime(path, (t, t))
        return datetime.fromtimestamp(t, tz=timezone.utc).isoformat(timespec="microseconds")

    def state_entry(self, file_id):
        return json.loads((self.reg / "_state.json").read_text())["files"][file_id]

    def test_state_stores_mtime_and_reports_changes(self):
        fid = "schema=users/customer_id=c1/a.json"
        p = self.put(fid, {"id": 1})
        t1 = self.set_mtime(p, 0)
        r = self.run_once()
        self.assertEqual([(c["change"], c["previous_modified_at"]) for c in r.changes], [("added", None)])
        self.assertEqual(self.state_entry(fid)["modified_at"], t1)

        # Touched (newer mtime, same content): found by find, not reparsed, time recorded.
        t2 = self.set_mtime(p, 10)
        r = self.run_once()
        self.assertEqual(r.processed, [])
        self.assertEqual([c["change"] for c in r.changes], ["touched"])
        self.assertEqual(self.state_entry(fid)["modified_at"], t2)

        # Content edit: reparsed and reported as modified with old and new times.
        p.write_text(json.dumps({"id": 2}))
        t3 = self.set_mtime(p, 20)
        r = self.run_once()
        [ch] = r.changes
        self.assertEqual((ch["change"], ch["previous_modified_at"], ch["modified_at"]), ("modified", t2, t3))
        self.assertEqual(self.rows("c1")[0]["id"], "2")

    def test_checkpoint_file_and_find_eligibility(self):
        a = self.put("schema=users/customer_id=c1/a.json", {"id": 1})
        b = self.put("schema=users/customer_id=c1/b.json", {"id": 2})
        r = self.run_once()
        self.assertIsNone(r.since)  # first run: everything eligible
        self.assertEqual(len(r.eligible), 2)
        checkpoint = (self.reg / "_last_processed_time").read_text().strip()
        self.assertEqual(checkpoint, r.checkpoint)

        # Move both files' mtimes well before the checkpoint: find reports nothing,
        # so nothing is even hashed.
        self.set_mtime(a, -3600)
        self.set_mtime(b, -3600)
        r = self.run_once()
        self.assertEqual(r.since.isoformat(timespec="seconds"), checkpoint)
        self.assertEqual(r.eligible, [])
        self.assertEqual(len(r.skipped), 2)

        # Only the modified file is eligible.
        a.write_text(json.dumps({"id": 10}))
        self.set_mtime(a, 30)
        r = self.run_once()
        self.assertEqual(r.eligible, ["schema=users/customer_id=c1/a.json"])
        self.assertEqual(sorted(x["id"] for x in self.rows("c1")), ["10", "2"])

    def test_new_file_with_old_mtime_is_still_picked_up(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1})
        self.run_once()
        moved = self.put("schema=users/customer_id=c1/moved.json", {"id": 7})
        self.set_mtime(moved, -86400)  # e.g. `mv` / `cp -p` keeps the old mtime
        r = self.run_once()
        self.assertEqual(r.processed, ["schema=users/customer_id=c1/moved.json"])

    def test_delete_removes_rows_from_output_file(self):
        self.put("schema=users/customer_id=c1/a.json", {"id": 1})
        b = self.put("schema=users/customer_id=c1/b.json", [{"id": 2}, {"id": 3}])
        self.run_once()
        self.assertEqual(len(self.rows("c1")), 3)
        b.unlink()
        r = self.run_once()
        self.assertEqual([c["change"] for c in r.changes], ["removed"])
        self.assertEqual([x["file_id"] for x in self.rows("c1")], ["schema=users/customer_id=c1/a.json"])

    def test_failed_update_of_existing_file_is_retried(self):
        fid = "schema=users/customer_id=c1/a.json"
        p = self.put(fid, {"id": 1})
        self.run_once()
        p.write_text("{broken")
        self.set_mtime(p, 10)
        r = self.run_once()
        self.assertIn(fid, r.failed)
        self.assertEqual(self.rows("c1")[0]["id"], "1")  # old data kept
        self.assertTrue(self.state_entry(fid)["needs_retry"])
        # Fixed later, but with an mtime older than the checkpoint: still retried.
        p.write_text(json.dumps({"id": 5}))
        self.set_mtime(p, -3600)
        r = self.run_once()
        self.assertEqual(r.processed, [fid])
        self.assertEqual(self.rows("c1")[0]["id"], "5")
        self.assertNotIn("needs_retry", self.state_entry(fid))

if __name__ == "__main__":
    unittest.main()
