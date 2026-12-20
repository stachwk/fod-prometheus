#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Read-only adapter for FOD 3.5.22-3.5.38 cluster JSON (contract v1)."""
import argparse
import collections
import json
import os
import re
import selectors
import signal
import subprocess
import sys
import threading
import time
from http.server import BaseHTTPRequestHandler, HTTPServer

VERSION = "0.1.0"
MAX_OUTPUT = 2 * 1024 * 1024
MAX_SLOTS = 32
MAX_SESSIONS = 128


def print_err(str):
    print(f"stderr: {str}", file=sys.stderr)


# Nazwa, typ, sciezka JSON, przelicznik, opis; jednostki bazowe Prometheus.
METRICS = [
    ("read_bytes_total", "counter", "read.completed_bytes", 1, "Observed completed read bytes"),
    ("write_bytes_total", "counter", "write.completed_bytes", 1, "Observed completed write bytes"),
    ("copy_bytes_total", "counter", "copy.completed_bytes", 1, "Observed completed copy bytes"),
    ("db_operations_total", "counter", "database.operation_count", 1, "Repository operations, not SQL statement count"),
    ("db_operation_failures_total", "counter", "database.operation_failures", 1, "Repository operation failures"),
    ("db_pool_connections_active", "gauge", "database.active_connections", 1, "Active connections in the observed FUSE repository pool"),
    ("db_pool_connections_limit", "gauge", "database.connection_limit", 1, "Observed FUSE repository pool limit"),
    ("db_pool_connections_live", "gauge", "database.live_connections", 1, "Live connections in the observed pool"),
    ("db_pool_acquisitions_queued", "gauge", "database.queued_acquisitions", 1, "Queued pool acquisitions"),
    ("db_pool_acquisitions_total", "counter", "database.acquisition_count", 1, "Pool acquisitions"),
    ("db_pool_wait_seconds_total", "counter", "database.acquisition_wait_micros_total", 1e-6, "Total acquisition wait duration"),
    ("db_transactions_total", "counter", "database.transaction_count", 1, "Repository transactions"),
    ("db_transaction_failures_total", "counter", "database.transaction_failures", 1, "Repository transaction failures"),
    ("db_transaction_seconds_total", "counter", "database.transaction_micros_total", 1e-6, "Total repository transaction duration"),
    ("persist_operations_total", "counter", "persistence.persist_operation_count", 1, "Persist operations"),
    ("persist_failures_total", "counter", "persistence.persist_operation_failures", 1, "Persist operation failures"),
    ("persist_copy_stages_total", "counter", "persistence.persist_copy_stage_count", 1, "Persist COPY stages"),
    ("persist_copy_seconds_total", "counter", "persistence.persist_copy_stage_micros_total", 1e-6, "Total persist COPY stage duration"),
    ("persist_merge_stages_total", "counter", "persistence.persist_data_blocks_merge_count", 1, "Persist merge stages"),
    ("persist_merge_seconds_total", "counter", "persistence.persist_data_blocks_merge_micros_total", 1e-6, "Total persist merge stage duration"),
    ("persist_input_bytes_total", "counter", "persistence.persist_input_bytes_total", 1, "Logical persist input bytes"),
    ("persist_input_rows_total", "counter", "persistence.persist_input_rows_total", 1, "Persist input rows"),
    ("persist_transaction_seconds_total", "counter", "persistence.persist_transaction_micros_total", 1e-6, "Total persist transaction duration"),
    ("persist_transactions_total", "counter", "persistence.persist_transaction_count", 1, "Persist transactions"),
    ("payload_in_flight_bytes", "gauge", "persistence.in_flight_bytes", 1, "Logical global payload in flight; not RSS"),
    ("payload_queued_bytes", "gauge", "persistence.queued_bytes", 1, "Queued logical payload bytes"),
    ("payload_reserved_bytes", "gauge", "persistence.reserved_bytes", 1, "Reserved logical payload bytes"),
    ("payload_limit_bytes", "gauge", "persistence.in_flight_limit_bytes", 1, "Logical payload limit; zero means disabled"),
    ("payload_backpressure_events_total", "counter", "persistence.backpressure_events", 1, "Payload backpressure events"),
    ("heartbeat_failures_total", "counter", "database.heartbeat_failures", 1, "Observed repository heartbeat failures; not all session or lease failures"),
    ("heartbeat_operations_total", "counter", "database.heartbeat_count", 1, "Observed repository heartbeat operations"),
    ("replica_reads_total", "counter", "database.replica_reads", 1, "Replica read operations"),
    ("replica_lag_fallbacks_total", "counter", "database.replica_lag_fallbacks", 1, "Replica lag fallbacks"),
    ("replica_pool_pressure_fallbacks_total", "counter", "database.replica_pool_pressure_fallbacks", 1, "Replica pool pressure fallbacks"),
    ("fuse_effective_max_write_bytes", "gauge", "fuse_compatibility.effective_max_write_bytes", 1, "Negotiated maximum write size"),
    ("fuse_effective_max_readahead_bytes", "gauge", "fuse_compatibility.effective_max_readahead_bytes", 1, "Negotiated maximum readahead"),
]
TASK_METRICS = [
    ("tasks_completed_total", "counter", "completed_tasks", 1, "Completed logical tasks"),
    ("tasks_failed_total", "counter", "failed_tasks", 1, "Failed logical tasks"),
    ("tasks_active", "gauge", "active_tasks", 1, "Active logical tasks"),
    ("tasks_queued", "gauge", "queued_tasks", 1, "Queued logical tasks"),
    ("tasks_backpressure_events_total", "counter", "backpressure_events", 1, "Task backpressure events"),
    ("tasks_elapsed_seconds_total", "counter", "elapsed_micros", 1e-6, "Accumulated task elapsed duration; may overlap"),
]


# Akceptuj zakres wersji objety analiza kontraktu.
# Schemat JSON i schemat sesji sa sprawdzane niezaleznie.
def supported_fod_version(version):
    if not isinstance(version, str):
        return False

    match = re.fullmatch(r"3\.5\.(0|[1-9][0-9]{0,2})", version)

    if match is None:
        return False

    return 22 <= int(match.group(1)) <= 38


def uint(value):
    return type(value) is int and 0 <= value <= 2**64 - 1


def get_value(obj, path):
    for key in path.split("."):
        if not isinstance(obj, dict):
            return None
        obj = obj.get(key)
    return obj if uint(obj) else None


# Nie przyjmuj dowolnych etykiet z telemetrii. Sloty sa jawne i ograniczone.
def validate_config(cfg):
    if not isinstance(cfg, dict):
        raise ValueError("config")
    command = cfg.get("command", ["fod-monitor", "cluster", "--json"])
    if not isinstance(command, list) or not command or len(command) > 64 or not all(isinstance(x, str) and x and len(x) <= 4096 for x in command):
        raise ValueError("command")
    slots = cfg.get("slots")
    if not isinstance(slots, dict) or not 1 <= len(slots) <= MAX_SLOTS:
        raise ValueError("slots")
    for alias, selector in slots.items():
        if not re.fullmatch(r"[a-zA-Z0-9_-]{1,48}", alias) or not isinstance(selector, dict):
            raise ValueError("slot alias")
        if set(selector) - {"host_name", "mountpoint"} or not isinstance(selector.get("host_name"), str) or not selector["host_name"]:
            raise ValueError("slot selector")
        if any(not isinstance(v, str) or not v or len(v) > 4096 for v in selector.values()):
            raise ValueError("slot selector value")
    interval = cfg.get("interval_seconds", 10)
    timeout = cfg.get("timeout_seconds", 5)
    age = cfg.get("max_sample_age_seconds", 30)
    if any(type(x) is not int for x in (interval, timeout, age)) or not 5 <= interval <= 300 or not 1 <= timeout < interval or not 15 <= age <= 300:
        raise ValueError("collection limits")
    return command, slots, interval, timeout, age


# Ograniczony odczyt stdout, bez shella i bez ujawniania stderr producenta.
def collect(command, timeout):
    proc = subprocess.Popen(command, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL, stdin=subprocess.DEVNULL, start_new_session=True)
    deadline = time.monotonic() + timeout
    data = bytearray()
    completed = False
    try:
        with selectors.DefaultSelector() as sel:
            sel.register(proc.stdout, selectors.EVENT_READ)
            while True:
                left = deadline - time.monotonic()
                if left <= 0 or not sel.select(left):
                    raise TimeoutError("collector timeout")
                chunk = os.read(proc.stdout.fileno(), min(65536, MAX_OUTPUT + 1 - len(data)))
                if not chunk:
                    break
                data.extend(chunk)
                if len(data) > MAX_OUTPUT:
                    raise ValueError("collector output too large")
        rc = proc.wait(timeout=max(0.001, deadline - time.monotonic()))
        completed = True
        if rc != 0:
            raise ValueError("collector command failed")
        return json.loads(data)
    finally:
        # Zabij grupe takze wtedy, gdy proces potomny utrzymuje pipe.
        if not completed:
            try:
                os.killpg(proc.pid, signal.SIGKILL)
            except ProcessLookupError:
                pass
        proc.wait()
        proc.stdout.close()


class Exporter:
    def __init__(self, slots, max_age):
        self.slots = slots
        self.max_age = max_age
        self.source_key = None
        self.state = {alias: {"key": None, "seq": None, "epoch": None, "raw": {}, "totals": {}, "breaks": 0} for alias in slots}

    def invalidate(self, alias):
        state = self.state[alias]
        if state["key"] is not None:
            state["breaks"] += 1
        state.update(key=None, seq=None, epoch=None, raw={})

    def render(self, data, collection_seconds=0):
        families = collections.defaultdict(list)
        definitions = {}

        def add(name, typ, help_text, value, labels=None):
            name = "fod_" + name
            definitions[name] = (typ, help_text)
            tag = "{" + ",".join(f'{k}="{v}"' for k, v in sorted(labels.items())) + "}" if labels else ""
            families[name].append(f"{name}{tag} {value}")

        # Wymagaj dokladnie przetestowanego formatu, wersji i primary read-only.
        cluster = data.get("cluster") if isinstance(data, dict) else None
        source = cluster.get("source") if isinstance(cluster, dict) else None
        sessions = cluster.get("sessions") if isinstance(cluster, dict) else None
        good = (isinstance(data, dict) and type(data.get("schema_version")) is int and data["schema_version"] == 1
                and supported_fod_version(data.get("fod_version")) and isinstance(source, dict)
                and source.get("role") == "primary-read-only"
                and all(isinstance(source.get(k), str) and source[k] for k in ("authority", "database"))
                and isinstance(sessions, list)
                and len(sessions) <= MAX_SESSIONS and all(isinstance(s, dict) for s in sessions))
        # Zmiana zrodla wymaga nowej bazy odniesienia, bez eksportu adresow.
        source_key = (source["authority"], source["database"]) if good else None
        if source_key != self.source_key:
            for alias in self.slots:
                self.invalidate(alias)
            self.source_key = source_key
        add("collector_up", "gauge", "Supported read-only primary snapshot obtained", int(good))
        add("collector_duration_seconds", "gauge", "Last collection duration", max(0, collection_seconds))
        matches = {a: [i for i, s in enumerate(sessions) if all(s.get(k) == v for k, v in selector.items())] if good else [] for a, selector in self.slots.items()}
        claims = collections.Counter(i for ids in matches.values() for i in ids)
        for alias, ids in matches.items():
            labels = {"slot": alias}
            valid = len(ids) == 1 and claims[ids[0]] == 1
            session = sessions[ids[0]] if valid else {}
            stats = session.get("stats")
            seq = session.get("sample_seq")
            epoch = session.get("sample_epoch_micros")
            age = session.get("sample_age_seconds")
            sid = session.get("session_id")
            publish_ms = stats.get("publish_interval_millis") if isinstance(stats, dict) else None
            valid = (valid and supported_fod_version(session.get("fod_version")) and isinstance(stats, dict)
                     and type(stats.get("schema_version")) is int and stats["schema_version"] == 2
                     and all(uint(x) for x in (seq, epoch, age, sid, publish_ms))
                     and sid > 0 and epoch > 0 and seq > 0 and stats.get("sample_seq") == seq
                     and 500 <= publish_ms <= 60000 and age <= min(self.max_age, max(15, 3 * ((publish_ms + 999)//1000))))
            state = self.state[alias]
            # Cofniecie czasu/sekwencji albo zmiana sesji oznacza przerwe, nie przyrost.
            if valid and state["key"] == sid and (seq < state["seq"] or epoch < state["epoch"] or (seq == state["seq"]) != (epoch == state["epoch"])):
                valid = False
            add("telemetry_up", "gauge", "Exactly one fresh supported session for configured slot", int(valid), labels)
            if not valid:
                self.invalidate(alias)
            else:
                if state["key"] != sid:
                    self.invalidate(alias)
                    state["key"] = sid
                add("telemetry_sample_age_seconds", "gauge", "Sample age reported by source database at collection", age, labels)
                hb = session.get("heartbeat_age_seconds")
                if uint(hb):
                    add("heartbeat_age_seconds", "gauge", "Session heartbeat age at collection", hb, labels)
                add("telemetry_publish_interval_seconds", "gauge", "Configured publication interval", publish_ms / 1000, labels)
                new_sample = state["seq"] != seq
                specs = [(n,t,p,scale,h,labels) for n,t,p,scale,h in METRICS]
                specs.extend((n,t,f"{lane}.{p}",scale,h,{**labels,"operation":lane}) for lane in ("read","write","copy") for n,t,p,scale,h in TASK_METRICS)
                for name, typ, path, scale, help_text, tags in specs:
                    raw = get_value(stats, path)
                    metric_key = (name, tags.get("operation"))
                    if raw is None:
                        if metric_key in state["raw"]:
                            state["breaks"] += 1
                            state["raw"].pop(metric_key)
                        continue
                    if typ == "counter":
                        previous = state["raw"].get(metric_key)
                        total = state["totals"].get(metric_key, 0)
                        if previous is not None:
                            if raw < previous or (not new_sample and raw != previous):
                                state["breaks"] += 1
                            elif new_sample:
                                total += raw - previous
                        state["raw"][metric_key] = raw
                        state["totals"][metric_key] = total
                        value = total
                    else:
                        value = raw
                    add(name, typ, help_text, value if scale == 1 else value * scale, tags)
                state["seq"] = seq
                state["epoch"] = epoch
            add("telemetry_discontinuities_total", "counter", "Observed session or metric baseline discontinuities", state["breaks"], labels)
        # Wszystkie serie jednej rodziny musza byc razem, z unikalnymi etykietami.
        lines = []
        for name in sorted(families):
            typ, help_text = definitions[name]
            lines.extend([f"# HELP {name} {help_text}", f"# TYPE {name} {typ}", *families[name]])
        return ("\n".join(lines) + "\n").encode("utf-8")


def main():
    parser = argparse.ArgumentParser(description="FOD Prometheus exporter")
    parser.add_argument("--config", required=True)
    parser.add_argument("--port", type=int, default=9818)
    parser.add_argument("--once", action="store_true", help="Collect once and write metrics to stdout")
    parser.add_argument("--verbose", type=int, choices=(0, 1), default=0)
    args = parser.parse_args()
    try:
        with open(args.config, "rb") as handle:
            raw = handle.read(65537)
        if len(raw) > 65536:
            raise ValueError("config size")
        command, slots, interval, timeout, age = validate_config(json.loads(raw))
        exporter = Exporter(slots, age)
    except (OSError, ValueError, TypeError):
        if args.verbose == 1:
            print_err("Invalid configuration")
        return 2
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
                print_err("Collection failed; source metrics withheld")
        result = exporter.render(data, time.monotonic()-start)
        with lock:
            body, last = result, time.monotonic()
        return result

    if args.once:
        # Jedna probka inicjuje liczniki; do pomiaru delt potrzebny jest proces ciagly.
        result = poll()
        sys.stdout.buffer.write(result)
        return 0 if b"\nfod_collector_up 1\n" in result else 1

    def loop():
        while not stop.is_set():
            start = time.monotonic()
            poll()
            stop.wait(max(0, interval - (time.monotonic()-start)))

    class Handler(BaseHTTPRequestHandler):
        def setup(self):
            self.request.settimeout(2)
            super().setup()

        def log_message(self, fmt, *values):
            # Nie loguj danych przekazanych przez klienta HTTP.
            pass

        def do_GET(self):
            if self.path != "/metrics":
                self.send_error(404)
                return
            with lock:
                payload = body if time.monotonic()-last <= interval+timeout+2 else None
            if payload is None:
                # Zatrzymanie kolektora nie moze udawac aktualnej telemetrii.
                self.send_error(503)
                return
            self.send_response(200)
            self.send_header("Content-Type", "text/plain; version=0.0.4; charset=utf-8")
            self.send_header("Content-Length", str(len(payload)))
            self.end_headers()
            self.wfile.write(payload)

    # Pierwsza wersja celowo tylko loopback; bez publicznego endpointu HTTP.
    try:
        server = HTTPServer(("127.0.0.1", args.port), Handler)
    except (OSError, OverflowError):
        if args.verbose == 1:
            print_err("Cannot bind exporter")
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
        worker.join(timeout=timeout+2)
    return 0


if __name__ == "__main__":
    sys.exit(main())
