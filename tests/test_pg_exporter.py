#!/usr/bin/env python
# -*- coding: utf-8 -*-

import copy
import unittest
from decimal import Decimal

from pg_exporter import DATA_SIZES, PgExporter, geometry, psql_command, setting_value


def sample(block=32768):
    return {
        "version": 180007, "block_size": block, "wal_block_size": 8192,
        "wal_segment_size": 16777216, "read_only": True, "replica": False,
        "source": ["example.invalid", 5432, "2026-01-01", "test", 16384],
        "track_io_timing": True, "track_wal_io_timing": False,
        "database": {"blks_read": 10, "blks_hit": 20, "reset": None},
        "checkpointer": {"buffers_written": 10, "reset": None},
        "bgwriter": {"buffers_clean": 10, "reset": None},
        "wal": {"wal_bytes": 1000, "reset": None},
        "io": [{"object": "relation", "read_bytes": 1000, "write_bytes": 1000,
                "reads": 1, "read_time": 1.5, "reset": [["client backend", "normal", None]]},
               {"object": "wal", "write_bytes": 1000, "write_time": 1.5,
                "reset": [["client backend", "normal", None]]}],
        "settings": {"shared_buffers": {"setting": "100", "unit": f"{block//1024}kB"},
                     "checkpoint_timeout": {"setting": "300", "unit": "s"}},
    }


def values(body):
    return {line.rsplit(" ", 1)[0]: Decimal(line.rsplit(" ", 1)[1])
            for line in body.decode().splitlines() if not line.startswith("#")}


class PgTests(unittest.TestCase):
    def test_all_data_sizes(self):
        for block in sorted(DATA_SIZES):
            with self.subTest(block=block):
                e = PgExporter()
                a = sample(block)
                self.assertEqual(values(e.render(a))["fod_pg_block_size_bytes"], block)
                b = copy.deepcopy(a)
                for group, field in (("database", "blks_read"), ("database", "blks_hit"),
                                     ("checkpointer", "buffers_written"), ("bgwriter", "buffers_clean")):
                    b[group][field] += 100
                b["wal"]["wal_bytes"] += 456
                b["io"][0]["read_bytes"] += 123
                b["io"][0]["read_time"] += 2.5
                v = values(e.render(b))
                for name in ("database_buffer_read", "database_buffer_hit",
                             "checkpointer_buffer_written", "bgwriter_buffer_clean"):
                    self.assertEqual(v[f"fod_pg_{name}_bytes_total"], 100 * block)
                self.assertEqual(v["fod_pg_wal_generated_bytes_total"], 456)
                self.assertEqual(v['fod_pg_io_read_bytes_total{object="relation"}'], 123)
                self.assertEqual(v['fod_pg_io_read_seconds_total{object="relation"}'], Decimal("0.0025"))
                self.assertEqual(v["fod_pg_setting_shared_buffers_bytes"], 100 * block)
                self.assertEqual(v["fod_pg_wal_block_size_bytes"], 8192)

    def test_independent_wal_geometry(self):
        a = sample()
        a["wal_block_size"] = 16384
        a["wal_segment_size"] = 67108864
        self.assertEqual(geometry(a), (32768, 16384, 67108864))

    def test_invalid_geometry(self):
        for key, bad in (("block_size", 0), ("block_size", None),
                         ("block_size", "8192"), ("wal_block_size", 0),
                         ("wal_segment_size", 123), ("version", 170000)):
            a = sample()
            a[key] = bad
            v = values(PgExporter().render(a))
            self.assertEqual(v["fod_pg_collector_up"], 0)
            self.assertNotIn("fod_pg_block_size_bytes", v)

    def test_units(self):
        for unit, expected in (("8kB", 8192), ("32kB", 32768), ("MB", 1048576)):
            self.assertEqual(setting_value({"setting": "2", "unit": unit}, "bytes"), 2 * expected)
        self.assertEqual(setting_value({"setting": "5", "unit": "min"}, "seconds"), 300)
        self.assertEqual(setting_value({"setting": "250", "unit": "ms"}, "seconds"), Decimal("0.25"))
        self.assertIsNone(setting_value({"setting": "2", "unit": "blocks"}, "bytes"))
        self.assertIsNone(setting_value({"setting": "2", "unit": "s"}, "bytes"))

    def test_null_and_disabled_timing(self):
        a = sample()
        a["io"][0]["read_bytes"] = None
        v = values(PgExporter().render(a))
        self.assertNotIn('fod_pg_io_read_bytes_total{object="relation"}', v)
        self.assertNotIn('fod_pg_io_write_seconds_total{object="wal"}', v)

    def test_reset_and_source_change(self):
        e = PgExporter()
        a = sample()
        e.render(a)
        a["database"]["blks_read"] += 2
        name = "fod_pg_database_buffer_read_bytes_total"
        self.assertEqual(values(e.render(a))[name], 65536)
        a["database"]["reset"] = "reset"
        a["database"]["blks_read"] += 1000
        self.assertEqual(values(e.render(a))[name], 65536)
        a["source"][2] = "restart"
        a["database"]["blks_read"] += 1000
        self.assertEqual(values(e.render(a))[name], 65536)
        a["database"]["blks_read"] += 1
        self.assertEqual(values(e.render(a))[name], 98304)

    def test_failure_and_rebaseline(self):
        e = PgExporter()
        a = sample()
        e.render(a)
        self.assertEqual(values(e.render(None))["fod_pg_collector_up"], 0)
        a["database"]["blks_read"] += 1000
        self.assertEqual(values(e.render(a))["fod_pg_database_buffer_read_bytes_total"], 0)

    def test_temp_relation(self):
        a = sample()
        a["io"].append({"object": "temp_relation", "write_bytes": 100, "reset": []})
        e = PgExporter()
        self.assertEqual(values(e.render(a))["fod_pg_collector_up"], 1)
        a["io"][-1]["write_bytes"] += 321
        self.assertEqual(values(e.render(a))['fod_pg_io_write_bytes_total{object="temp_relation"}'], 321)

    def test_counter_decrease_and_missing_field(self):
        e = PgExporter()
        a = sample()
        key = "fod_pg_database_buffer_read_bytes_total"
        e.render(a)
        a["database"]["blks_read"] = 12
        self.assertEqual(values(e.render(a))[key], 65536)
        a["database"]["blks_read"] = 1
        self.assertEqual(values(e.render(a))[key], 65536)
        del a["database"]["blks_read"]
        self.assertNotIn(key, values(e.render(a)))
        a["database"]["blks_read"] = 100
        self.assertEqual(values(e.render(a))[key], 65536)

    def test_geometry_change_and_database_oid(self):
        e = PgExporter()
        a = sample()
        key = "fod_pg_database_buffer_read_bytes_total"
        e.render(a)
        a["block_size"] = 8192
        a["database"]["blks_read"] = 1000
        self.assertEqual(values(e.render(a))[key], 0)
        a["database"]["blks_read"] += 1
        self.assertEqual(values(e.render(a))[key], 8192)
        a["source"][4] += 1
        a["database"]["blks_read"] += 1000
        self.assertEqual(values(e.render(a))[key], 8192)

    def test_psql_commands(self):
        command = psql_command(["psql"])
        statements = [command[i+1] for i, v in enumerate(command) if v == "-c"]
        self.assertEqual(statements[0], "BEGIN READ ONLY")
        self.assertEqual(statements[-1], "ROLLBACK")
        self.assertEqual(len([s for s in statements if s.startswith("SELECT jsonb_build_object")]), 1)
        self.assertIn("SET LOCAL TIME ZONE 'UTC'", statements)
        self.assertIn("ON_ERROR_STOP=1", command)

    def test_no_sensitive_labels(self):
        body = PgExporter().render(sample()).decode()
        self.assertNotIn("example.invalid", body)
        self.assertNotIn("2026-01-01", body)

    def test_duplicate_object_and_writable_rejected(self):
        a = sample()
        a["io"].append(copy.deepcopy(a["io"][0]))
        self.assertEqual(values(PgExporter().render(a))["fod_pg_collector_up"], 0)
        a = sample()
        a["read_only"] = False
        self.assertEqual(values(PgExporter().render(a))["fod_pg_collector_up"], 0)


if __name__ == "__main__":
    unittest.main()
