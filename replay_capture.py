#!/usr/bin/env python
# -*- coding: utf-8 -*-
"""Validate already captured OBS-01A JSON without connecting to PostgreSQL."""
import argparse
import json
import sys
from pathlib import Path
from exporter import Exporter, MAX_OUTPUT


def print_err(str):
    print(f"stderr: {str}", file=sys.stderr)


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument("directory")
    parser.add_argument("--host-a", required=True)
    parser.add_argument("--host-b", required=True)
    parser.add_argument("--verbose", type=int, choices=(0, 1), default=0)
    args = parser.parse_args()
    # Jawne aliasy testowe; rzeczywiste nazwy nie trafiaja do metryk.
    slots = {"client_a": {"host_name": args.host_a}, "client_b": {"host_name": args.host_b}}
    if args.host_a == args.host_b:
        if args.verbose == 1:
            print_err("Two distinct host selectors required")
        return 2
    exporter = Exporter(slots, 30)
    expected = {"read_bytes_total": 16777216, "write_bytes_total": 8388608,
                "persist_operations_total": 1, "db_operation_failures_total": 0,
                "heartbeat_failures_total": 0}
    previous = {}
    try:
        for name in ("baseline", "workload", "followup"):
            with (Path(args.directory) / (name + ".json")).open("rb") as handle:
                raw = handle.read(MAX_OUTPUT+1)
            if len(raw) > MAX_OUTPUT:
                raise ValueError("capture too large")
            data = json.loads(raw)
            # Odtwarzanie historyczne: wiek pochodzi z chwili oryginalnego pomiaru.
            text = exporter.render(data).decode()
            if "\nfod_collector_up 1\n" not in text:
                raise ValueError("collector invalid")
            for alias, selector in slots.items():
                matches = [s for s in data["cluster"]["sessions"] if s.get("host_name") == selector["host_name"]]
                if len(matches) != 1:
                    raise ValueError("ambiguous capture slot")
                session = matches[0]
                current = (session["session_id"], session["sample_seq"], session["sample_epoch_micros"])
                if alias in previous:
                    old = previous[alias]
                    if not (current[0] == old[0] and current[1] > old[1] and current[2] > old[2]):
                        raise ValueError("capture sequence did not advance")
                previous[alias] = current
                if f'fod_telemetry_up{{slot="{alias}"}} 1\n' not in text:
                    raise ValueError("slot unavailable")
                if name == "workload":
                    for key, value in expected.items():
                        if f'fod_{key}{{slot="{alias}"}} {value}\n' not in text:
                            raise ValueError("unexpected workload delta")
                    print(f"{alias}: workload delta PASS")
            print(f"{name}: PASS")
    except (OSError, ValueError, TypeError, KeyError):
        if args.verbose == 1:
            print_err("Capture missing, unsupported or unexpected counters")
        return 1
    print("OBS01B_CAPTURE_REPLAY=PASS")
    return 0


if __name__ == "__main__":
    sys.exit(main())
