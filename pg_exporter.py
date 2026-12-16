#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Optional PG18 supplemental collector; no changes to PostgreSQL or FOD."""

import argparse
import collections
import json
import re
import subprocess
import sys
import threading
import time
from decimal import Decimal, InvalidOperation
from http.server import BaseHTTPRequestHandler, HTTPServer

from exporter import collect


# Stala kwerenda: jeden serwer, jedna transakcja tylko do odczytu.
SQL = """
BEGIN READ ONLY;
SET LOCAL search_path = pg_catalog;
SET LOCAL TIME ZONE 'UTC';
SET LOCAL statement_timeout = '3000ms';
SET LOCAL lock_timeout = '1000ms';
SET LOCAL stats_fetch_consistency = 'snapshot';
SELECT jsonb_build_object(
    'version', current_setting('server_version_num')::integer,
    'block_size', current_setting('block_size')::bigint,
    'wal_block_size', current_setting('wal_block_size')::bigint,
    'wal_segment_size', pg_size_bytes(current_setting('wal_segment_size')),
    'read_only', current_setting('transaction_read_only')::boolean,
    'replica', pg_is_in_recovery(),
    'source', jsonb_build_array(inet_server_addr(), inet_server_port(),
                               pg_postmaster_start_time(), current_database(),
                               (SELECT oid::bigint FROM pg_database WHERE datname = current_database())),
    'track_io_timing', current_setting('track_io_timing')::boolean,
    'track_wal_io_timing', current_setting('track_wal_io_timing')::boolean,
    'database', (SELECT jsonb_build_object(
        'blks_read', blks_read, 'blks_hit', blks_hit, 'reset', stats_reset)
        FROM pg_stat_database WHERE datname = current_database()),
    'checkpointer', (SELECT jsonb_build_object(
        'buffers_written', buffers_written, 'reset', stats_reset)
        FROM pg_stat_checkpointer),
    'bgwriter', (SELECT jsonb_build_object(
        'buffers_clean', buffers_clean, 'reset', stats_reset)
        FROM pg_stat_bgwriter),
    'wal', (SELECT jsonb_build_object('wal_bytes', wal_bytes, 'reset', stats_reset)
        FROM pg_stat_wal),
    'io', (SELECT jsonb_agg(to_jsonb(s) ORDER BY object) FROM (
        SELECT CASE WHEN object = 'temp relation' THEN 'temp_relation'
                    ELSE object END AS object,
            sum(read_bytes) AS read_bytes,
            sum(write_bytes) AS write_bytes, sum(extend_bytes) AS extend_bytes,
            sum(reads) AS reads, sum(writes) AS writes, sum(extends) AS extends,
            sum(fsyncs) AS fsyncs, sum(read_time) AS read_time,
            sum(write_time) AS write_time, sum(extend_time) AS extend_time,
            sum(fsync_time) AS fsync_time,
            jsonb_agg(jsonb_build_array(backend_type, context, stats_reset)
                      ORDER BY backend_type, context) AS reset
        FROM pg_stat_io GROUP BY pg_stat_io.object
    ) AS s),
    'settings', (SELECT jsonb_object_agg(name, jsonb_build_object(
        'setting', setting, 'unit', unit))
        FROM pg_settings WHERE name IN (
            'shared_buffers', 'effective_cache_size', 'work_mem',
            'maintenance_work_mem', 'wal_buffers', 'max_wal_size',
            'checkpoint_timeout', 'effective_io_concurrency',
            'maintenance_io_concurrency', 'max_connections'))
);
ROLLBACK;
"""

DATA_SIZES = frozenset((1024, 2048, 4096, 8192, 16384, 32768))
WAL_SIZES = frozenset((1024, 2048, 4096, 8192, 16384, 32768, 65536))
OBJECTS = frozenset(("relation", "temp_relation", "wal"))
SETTINGS = {
    "shared_buffers": "bytes", "effective_cache_size": "bytes",
    "work_mem": "bytes", "maintenance_work_mem": "bytes",
    "wal_buffers": "bytes", "max_wal_size": "bytes",
    "checkpoint_timeout": "seconds", "effective_io_concurrency": "count",
    "maintenance_io_concurrency": "count", "max_connections": "count",
}
IO_FIELDS = {
    "read_bytes": ("io_read_bytes_total", 1),
    "write_bytes": ("io_write_bytes_total", 1),
    "extend_bytes": ("io_extend_bytes_total", 1),
    "reads": ("io_reads_total", 1),
    "writes": ("io_writes_total", 1),
    "extends": ("io_extends_total", 1),
    "fsyncs": ("io_fsyncs_total", 1),
    "read_time": ("io_read_seconds_total", Decimal("0.001")),
    "write_time": ("io_write_seconds_total", Decimal("0.001")),
    "extend_time": ("io_extend_seconds_total", Decimal("0.001")),
    "fsync_time": ("io_fsync_seconds_total", Decimal("0.001")),
}


def print_err(str):
    print(f"stderr: {str}", file=sys.stderr)


def integer(value):
    return type(value) is int and 0 <= value <= 2**64 - 1


def number(value):
    # JSON nie powinien zawierac NaN, infinity, bool ani wartosci ujemnych.
    if type(value) not in (int, float):
        return None
    d = Decimal(str(value))
    return d if d.is_finite() and 0 <= d <= Decimal(2**64 - 1) else None


def geometry(data):
    if not isinstance(data, dict):
        raise ValueError("snapshot")
    version = data.get("version")
    block = data.get("block_size")
    wal = data.get("wal_block_size")
    segment = data.get("wal_segment_size")
    if not integer(version) or not 180000 <= version < 190000:
        raise ValueError("unsupported server version")
    if not integer(block) or block not in DATA_SIZES:
        raise ValueError("data geometry")
    if not integer(wal) or wal not in WAL_SIZES:
        raise ValueError("wal geometry")
    if (not integer(segment) or not 1048576 <= segment <= 1073741824
            or segment & (segment - 1) or segment % wal):
        raise ValueError("wal segment geometry")
    return block, wal, segment


def setting_value(row, kind):
    # Jednostka pochodzi z pg_settings, a nie z zalozenia o BLCKSZ.
    if not isinstance(row, dict):
        return None
    raw, unit = row.get("setting"), row.get("unit")
    if not isinstance(raw, str) or not re.fullmatch(r"[0-9]+(?:\.[0-9]+)?", raw):
        return None
    if len(raw) > 40:
        return None
    try:
        value = Decimal(raw)
        if kind == "count":
            return value if unit in (None, "") else None
        if not isinstance(unit, str):
            return None
        match = re.fullmatch(r"([1-9][0-9]{0,8})?(B|kB|MB|GB|TB|us|ms|s|min|h|d)", unit)
        if not match:
            return None
        prefix, suffix = match.groups()
        scales = ({"B": 1, "kB": 1024, "MB": 1024**2, "GB": 1024**3, "TB": 1024**4}
                  if kind == "bytes" else
                  {"us": Decimal("0.000001"), "ms": Decimal("0.001"), "s": 1,
                   "min": 60, "h": 3600, "d": 86400})
        if suffix not in scales:
            return None
        return value * int(prefix or "1") * scales[suffix]
    except (InvalidOperation, ValueError):
        return None


class PgExporter:
    def __init__(self):
        self.source = None
        self.raw = {}
        self.totals = {}
        self.breaks = 0

    def render(self, data, duration=0):
        families = collections.defaultdict(list)
        defs = {}
        seen = set()

        def emit(name, typ, value, obj=None):
            name = "fod_pg_" + name
            defs[name] = typ
            tag = '{object="' + obj + '"}' if obj else ""
            families[name].append(f"{name}{tag} {value}")

        def counter(name, value, reset, obj=None, scale=1):
            # Nie lacz przyrostow z roznych serwerow lub resetow statystyk.
            value = number(value)
            if value is None:
                return
            key = (name, obj)
            seen.add(key)
            previous = self.raw.get(key)
            total = self.totals.get(key, Decimal(0))
            if previous is not None:
                old, old_reset = previous
                if reset != old_reset or value < old:
                    self.breaks += 1
                else:
                    total += (value - old) * scale
            self.raw[key] = (value, reset)
            self.totals[key] = total
            emit(name, "counter", total, obj)

        good = False
        try:
            block, wal, segment = geometry(data)
            source = data.get("source")
            if (data.get("read_only") is not True or type(data.get("replica")) is not bool
                    or not isinstance(source, list) or len(source) != 5
                    or not all(v is None or isinstance(v, (str, int)) for v in source)
                    or not all(isinstance(v, str) and v for v in source[2:4])
                    or not integer(source[4]) or source[4] == 0
                    or any(type(data.get(k)) is not bool for k in ("track_io_timing", "track_wal_io_timing"))
                    or not isinstance(data.get("io"), list)
                    or len(data["io"]) > len(OBJECTS)
                    or not all(isinstance(r, dict) and isinstance(r.get("object"), str)
                               and r["object"] in OBJECTS and isinstance(r.get("reset"), list)
                               for r in data["io"])
                    or len({r["object"] for r in data["io"]}) != len(data["io"])):
                raise ValueError("snapshot structure")
            source_key = (tuple(source), block, wal, segment, data["version"], data["replica"])
            good = True
        except (ValueError, TypeError):
            source_key = None

        if source_key != self.source:
            if self.raw:
                self.breaks += 1
            self.raw.clear()
            self.source = source_key

        emit("collector_up", "gauge", int(good))
        emit("collector_duration_seconds", "gauge", max(0, duration))
        if good:
            emit("block_size_bytes", "gauge", block)
            emit("wal_block_size_bytes", "gauge", wal)
            emit("wal_segment_size_bytes", "gauge", segment)
            emit("server_version_num", "gauge", data["version"])
            emit("in_recovery", "gauge", int(data["replica"]))
            for key in ("track_io_timing", "track_wal_io_timing"):
                emit(key, "gauge", int(data[key]))

            # Liczniki blokow przeliczamy wedlug geometrii tego samego serwera.
            for group, field, name in (
                ("database", "blks_read", "database_buffer_read_bytes_total"),
                ("database", "blks_hit", "database_buffer_hit_bytes_total"),
                ("checkpointer", "buffers_written", "checkpointer_buffer_written_bytes_total"),
                ("bgwriter", "buffers_clean", "bgwriter_buffer_clean_bytes_total"),
            ):
                row = data.get(group)
                if isinstance(row, dict) and "reset" in row and integer(row.get(field)):
                    counter(name, row[field], row["reset"], scale=block)

            wal_row = data.get("wal")
            if isinstance(wal_row, dict) and "reset" in wal_row and integer(wal_row.get("wal_bytes")):
                counter("wal_generated_bytes_total", wal_row["wal_bytes"], wal_row["reset"])

            # PG18 podaje bajty bezposrednio; liczby operacji nie sa blokami.
            for row in data["io"]:
                obj = row["object"]
                timing = data["track_wal_io_timing"] if obj == "wal" else data["track_io_timing"]
                for field, (name, scale) in IO_FIELDS.items():
                    if field.endswith("_time") and not timing:
                        continue
                    counter(name, row.get(field), row["reset"], obj, scale)

            settings = data.get("settings")
            if isinstance(settings, dict):
                for name, kind in SETTINGS.items():
                    value = setting_value(settings.get(name), kind)
                    if value is not None:
                        suffix = "" if kind == "count" else "_" + kind
                        emit("setting_" + name + suffix, "gauge", value)

        # Brak pola, nieaktualna probka albo blad oznacza nowy baseline.
        for key in set(self.raw) - seen:
            self.raw.pop(key)
            self.breaks += 1
        emit("discontinuities_total", "counter", self.breaks)
        lines = []
        for name in sorted(families):
            lines.extend([f"# TYPE {name} {defs[name]}", *families[name]])
        return ("\n".join(lines) + "\n").encode()


def psql_command(command):
    # Oddzielne -c zachowuja jedna sesje i nie gubia wyniku SELECT przed ROLLBACK.
    # SQL jest stala wewnetrzna, bez srednikow w literalach lub danych uzytkownika.
    args = list(command) + ["-X", "-w", "-qAt", "-v", "ON_ERROR_STOP=1"]
    for statement in SQL.split(";"):
        if statement.strip():
            args.extend(["-c", statement.strip()])
    return args


def main():
    parser = argparse.ArgumentParser(description="FOD PostgreSQL 18 supplemental exporter")
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int, default=9819)
    parser.add_argument("--once", action="store_true")
    parser.add_argument("--verbose", type=int, choices=(0, 1), default=0)
    args = parser.parse_args()
    try:
        with open(args.config, "rb") as f:
            raw = f.read(65537)
        if len(raw) > 65536:
            raise ValueError("config size")
        cfg = json.loads(raw)
        if not isinstance(cfg, dict):
            raise ValueError("config")
        command = cfg.get("command", ["psql"])
        interval = cfg.get("interval_seconds", 10)
        timeout = cfg.get("timeout_seconds", 5)
        if (not isinstance(command, list) or not 1 <= len(command) <= 64
                or not all(isinstance(x, str) and 0 < len(x) <= 4096 for x in command)
                or type(interval) is not int or type(timeout) is not int
                or not 5 <= interval <= 300 or not 1 <= timeout < interval
                or not 1 <= args.port <= 65535):
            raise ValueError("config limits")
        # psql nie czyta .psqlrc, nie pyta o haslo i przerywa przy bledzie SQL.
        command = psql_command(command)
    except (OSError, ValueError, TypeError):
        if args.verbose == 1:
            print_err("Invalid configuration")
        return 2

    exporter = PgExporter()
    lock = threading.Lock()
    stop = threading.Event()
    body = exporter.render(None)
    last = time.monotonic()

    def poll():
        nonlocal body, last
        start = time.monotonic()
        try:
            data = collect(command, timeout)
        except (OSError, ValueError, TimeoutError, subprocess.SubprocessError):
            data = None
            if args.verbose == 1:
                print_err("PostgreSQL collection failed")
        result = exporter.render(data, time.monotonic() - start)
        with lock:
            body, last = result, time.monotonic()
        return result

    if args.once:
        result = poll()
        sys.stdout.buffer.write(result)
        return 0 if b"\nfod_pg_collector_up 1\n" in result else 1

    def loop():
        while not stop.is_set():
            start = time.monotonic()
            poll()
            stop.wait(max(0, interval - (time.monotonic() - start)))

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, fmt, *values):
            pass

        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            with lock:
                payload = body if time.monotonic() - last <= interval + timeout + 2 else None
            if payload is None:
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    try:
        server = HTTPServer(("127.0.0.1", args.port), Handler)
    except OSError:
        if args.verbose == 1:
            print_err("Cannot bind PostgreSQL exporter")
        return 2
    worker = threading.Thread(target=loop, daemon=True)
    worker.start()
    try:
        server.serve_forever()
    except KeyboardInterrupt:
        pass
    finally:
        stop.set()
        server.server_close()
        worker.join(timeout=timeout + 2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
