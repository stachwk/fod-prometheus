#!/usr/bin/env python
# -*- coding: utf-8 -*-
import copy
import time
import unittest
from exporter import Exporter, collect, validate_config


def snapshot(seq=1, session_id=101, written=100, age=0):
    return {"schema_version": 1, "fod_version": "3.5.22", "cluster": {
        "source": {"role": "primary-read-only", "authority": "SECRET_HOST", "database": "SECRET_DB"},
        "sessions": [{"session_id": session_id, "host_name": "SECRET_HOSTNAME", "mountpoint": "/secret/path", "fod_version": "3.5.22",
            "sample_seq": seq, "sample_epoch_micros": seq * 5000000, "sample_age_seconds": age, "heartbeat_age_seconds": 1,
            "stats": {"schema_version": 2, "sample_seq": seq, "publish_interval_millis": 5000,
                "read": {"completed_bytes": written*2, "completed_tasks": seq*2, "queued_tasks": 0},
                "write": {"completed_bytes": written, "completed_tasks": seq, "queued_tasks": 2},
                "database": {"connection_limit": 10, "operation_count": seq*20, "operation_failures": 0, "active_authority": "SECRET_ENDPOINT"},
                "persistence": {"persist_operation_count": seq, "persist_copy_stage_count": seq, "persist_copy_stage_micros_total": seq*123456, "in_flight_bytes": 0}}}]}}


class ExporterTests(unittest.TestCase):
    def setUp(self):
        self.exporter = Exporter({"client_a": {"host_name": "SECRET_HOSTNAME"}}, 30)

    def render(self, data):
        return self.exporter.render(data).decode()

    def test_baseline_and_delta(self):
        self.assertIn('fod_write_bytes_total{slot="client_a"} 0\n', self.render(snapshot()))
        text = self.render(snapshot(2, written=8388708))
        self.assertIn('fod_write_bytes_total{slot="client_a"} 8388608\n', text)
        self.assertIn('fod_persist_copy_seconds_total{slot="client_a"} 0.123456\n', text)
        self.assertIn('fod_tasks_queued{operation="write",slot="client_a"} 2\n', text)
        self.assertIn('fod_db_operation_failures_total{slot="client_a"} 0\n', text)

    def test_repeat_does_not_double_count(self):
        self.render(snapshot())
        a = self.render(snapshot(2, written=200))
        self.assertEqual(a, self.render(snapshot(2, written=200)))

    def test_new_session_no_false_delta(self):
        self.render(snapshot())
        self.render(snapshot(2, written=200))
        text = self.render(snapshot(1, session_id=102, written=999999))
        self.assertIn('fod_write_bytes_total{slot="client_a"} 100\n', text)
        self.assertIn('fod_telemetry_discontinuities_total{slot="client_a"} 1\n', text)
        self.assertIn('fod_write_bytes_total{slot="client_a"} 101\n', self.render(snapshot(2, session_id=102, written=1000000)))

    def test_gap_no_false_delta(self):
        self.render(snapshot())
        self.render(snapshot(2, written=200))
        self.assertNotIn('fod_write_bytes_total{', self.render(None))
        self.assertIn('fod_write_bytes_total{slot="client_a"} 100\n', self.render(snapshot(4, written=1000)))

    def test_stale(self):
        text = self.render(snapshot(age=16))
        self.assertIn('fod_telemetry_up{slot="client_a"} 0\n', text)
        self.assertNotIn('fod_write_bytes_total{', text)

    def test_missing_not_zero(self):
        data = snapshot()
        del data["cluster"]["sessions"][0]["stats"]["write"]["completed_bytes"]
        self.assertNotIn('fod_write_bytes_total{', self.render(data))

    def test_invalid_metric_types(self):
        for bad in (True, -1, "123", float("inf")):
            data = snapshot()
            data["cluster"]["sessions"][0]["stats"]["write"]["completed_bytes"] = bad
            self.assertNotIn('fod_write_bytes_total{', self.render(data))

    def test_no_sensitive_values(self):
        text = self.render(snapshot())
        for secret in ("SECRET", "/secret/path", "session_id", "101"):
            self.assertNotIn(secret, text)

    def test_ambiguous_slot(self):
        data = snapshot()
        data["cluster"]["sessions"].append(copy.deepcopy(data["cluster"]["sessions"][0]))
        self.assertIn('fod_telemetry_up{slot="client_a"} 0\n', self.render(data))

    def test_two_slots_cannot_claim_one_session(self):
        exporter = Exporter({"a": {"host_name": "SECRET_HOSTNAME"}, "b": {"host_name": "SECRET_HOSTNAME", "mountpoint": "/secret/path"}}, 30)
        text = exporter.render(snapshot()).decode()
        self.assertIn('fod_telemetry_up{slot="a"} 0', text)
        self.assertIn('fod_telemetry_up{slot="b"} 0', text)

    def test_read_only_primary_required(self):
        for role in ("replica", "unknown", "primary-writable"):
            data = snapshot()
            data["cluster"]["source"]["role"] = role
            self.assertIn('fod_collector_up 0\n', self.render(data))

    def test_reject_unsupported_schema_and_version(self):
        # Nieznany kontrakt monitora lub wersja spoza zakresu.
        for key, value in (
            ("schema_version", 0),
            ("schema_version", 2),
            ("schema_version", True),
            ("schema_version", "1"),
            ("fod_version", "3.5.21"),
            ("fod_version", "3.5.39"),
            ("fod_version", "3.6.0"),
        ):
            with self.subTest(key=key, value=value):
                data = snapshot()
                data[key] = value
                text = self.render(data)

                self.assertIn('fod_collector_up 0\n', text)
                self.assertIn(
                    'fod_telemetry_up{slot="client_a"} 0\n',
                    text,
                )
                self.assertNotIn('fod_write_bytes_total{', text)

        # Nieznany schemat statystyk nie uniewaznia monitora.
        for schema in (0, 1, 3, True, "2", None):
            with self.subTest(session_schema=schema):
                data = snapshot()
                data["cluster"]["sessions"][0]["stats"]["schema_version"] = schema
                text = self.render(data)

                self.assertIn('fod_collector_up 1\n', text)
                self.assertIn(
                    'fod_telemetry_up{slot="client_a"} 0\n',
                    text,
                )
                self.assertNotIn('fod_write_bytes_total{', text)

    def test_supported_mixed_versions(self):
        # Pelna macierz 17 wersji monitora i 17 wersji klienta.
        versions = [f"3.5.{patch}" for patch in range(22, 39)]

        for monitor in versions:
            for client in versions:
                with self.subTest(monitor=monitor, client=client):
                    exporter = Exporter(
                        {"client_a": {"host_name": "SECRET_HOSTNAME"}},
                        30,
                    )

                    # Pierwsza probka ustanawia baze odniesienia.
                    data = snapshot()
                    data["fod_version"] = monitor
                    data["cluster"]["sessions"][0]["fod_version"] = client

                    text = exporter.render(data).decode()

                    self.assertIn('fod_collector_up 1\n', text)
                    self.assertIn(
                        'fod_telemetry_up{slot="client_a"} 1\n',
                        text,
                    )
                    self.assertIn(
                        'fod_write_bytes_total{slot="client_a"} 0\n',
                        text,
                    )

                    # Druga probka musi zwrocic poprawny przyrost.
                    data = snapshot(2, written=200)
                    data["fod_version"] = monitor
                    data["cluster"]["sessions"][0]["fod_version"] = client

                    text = exporter.render(data).decode()

                    self.assertIn(
                        'fod_write_bytes_total{slot="client_a"} 100\n',
                        text,
                    )

    def test_unsupported_client_version(self):
        # Poprawny monitor nie oznacza poprawnej sesji klienta.
        for version in (
            "3.5.21", "3.5.39", "3.6.0", None, True, "3.5.028"
        ):
            with self.subTest(client=version):
                data = snapshot()
                data["fod_version"] = "3.5.38"
                data["cluster"]["sessions"][0]["fod_version"] = version

                text = self.render(data)

                self.assertIn('fod_collector_up 1\n', text)
                self.assertIn(
                    'fod_telemetry_up{slot="client_a"} 0\n',
                    text,
                )
                self.assertNotIn('fod_write_bytes_total{', text)

    def test_stale_supported_versions(self):
        # Nowa wersja nie moze omijac kontroli wieku probki.
        data = snapshot(age=31)
        data["fod_version"] = "3.5.38"
        data["cluster"]["sessions"][0]["fod_version"] = "3.5.28"

        text = self.render(data)

        self.assertIn('fod_collector_up 1\n', text)
        self.assertIn(
            'fod_telemetry_up{slot="client_a"} 0\n',
            text,
        )
        self.assertNotIn('fod_write_bytes_total{', text)

    def test_counter_decrease(self):
        self.render(snapshot())
        self.render(snapshot(2, written=200))
        self.assertIn('fod_write_bytes_total{slot="client_a"} 100\n', self.render(snapshot(3, written=10)))

    def test_sequence_rollback(self):
        self.render(snapshot(2))
        self.assertIn('fod_telemetry_up{slot="client_a"} 0\n', self.render(snapshot(1)))

    def test_source_change(self):
        self.render(snapshot())
        self.render(snapshot(2, written=200))
        data = snapshot(3, written=999999)
        data["cluster"]["source"]["authority"] = "OTHER_SOURCE"
        text = self.render(data)
        self.assertIn('fod_write_bytes_total{slot="client_a"} 100\n', text)
        self.assertIn('fod_telemetry_discontinuities_total{slot="client_a"} 1\n', text)

    def test_no_sessions(self):
        data = snapshot(); data["cluster"]["sessions"] = []
        text = self.render(data)
        self.assertIn('fod_collector_up 1\n', text)
        self.assertIn('fod_telemetry_up{slot="client_a"} 0\n', text)

    def test_config(self):
        validate_config({"slots": {"client_a": {"host_name": "host"}}})
        for cfg in ({"slots": {}}, {"slots": {'bad"label': {"host_name": "host"}}}, {"slots": {"a": {"host_name": "host"}}, "timeout_seconds": 10}):
            with self.assertRaises(ValueError):
                validate_config(cfg)

    def test_collect_success(self):
        self.assertEqual(collect(["/bin/echo", '{"ok":1}'], 10), {"ok": 1})

    def test_collect_failure(self):
        with self.assertRaises(ValueError):
            collect(["/bin/false"], 10)

    def test_collect_timeout(self):
        start = time.monotonic()
        with self.assertRaises(TimeoutError):
            collect(["/bin/sleep", "20"], 0.2)
        self.assertLess(time.monotonic()-start, 3)

    def test_collect_output_limit(self):
        with self.assertRaises(ValueError):
            collect(["/usr/bin/head", "-c", "3000000", "/dev/zero"], 10)


if __name__ == "__main__":
    unittest.main()
