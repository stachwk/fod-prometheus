# FOD session exporter validation — lt7300 (2026-12-17)

[Polski](session-exporter-validation.pl.md) · [Configuration](configuration.md) · [Monitoring role](monitor-role.md)

## Scope and environment

This records a **local session-exporter validation**, not production qualification. The test ran on laptop `lt7300` with `fod-monitor FOD 3.5.22`, local PostgreSQL 18.7 (database `foddbname`, container `fod-postgres`), and Python 3.13.7. No FOD data, schema, leases, PostgreSQL settings or exporter source were changed.

- Restricted `fod_monitor_login` (LOGIN, non-superuser) inherited `fod_observer` (NOLOGIN): `CONNECT`, `USAGE` on schema `fod`, and `SELECT` on `fod.client_sessions` and `fod.monitor_session_stats`.
- TCP access at `127.0.0.1:5432` with `PGPASSFILE` worked without an interactive password prompt. `fod-monitor cluster --json` returned valid JSON.
- Top-level keys: `schema_version`, `fod_version`, `generated_unix_seconds`, `cluster`; cluster keys: `source`, `summary`, `sessions`.

## Results

| Check | Result |
|---|---|
| Restricted-role monitor read | PASS |
| `exporter.py --once` | PASS |
| `GET http://127.0.0.1:9818/metrics` | HTTP 200 |
| `fod_collector_up` | `1` |
| `fod_telemetry_up{slot="client_a"}` | `0` — expected with stale data |
| `python3 -m unittest discover -s tests -v` | 34/34 PASS |
| Repository status after tests | No tracked changes |

## Why is `telemetry_up = 0`?

The monitor returned two sessions with the **same `host_name` + `mountpoint` pair** but distinct `session_id` values. Their `sample_age_seconds` were **589921** and **245926** seconds, against a configured **30-second** maximum. `summary.stale_telemetry_sessions = 2`. Neither sample was fresh, and the selector could not distinguish the historical sessions. `summary.active_sessions = 2` does not prove telemetry freshness.

The inspected `fod-stab09-lt-client` container only ran `sleep infinity`, without an active FOD mount. This does not establish that no client runs on another host. Both sessions reported an unusual `heartbeat_age_seconds = 850834177`; its calculation and meaning require separate investigation and were not used to infer lease state.

Do **not** extend `max_sample_age_seconds` to days, delete database sessions, or restart FOD clients merely to obtain `telemetry_up = 1`. Successful access to the observed tables does not qualify privileges for every installation.

## Repeat the non-mutating check

1. Confirm the database and restricted login following the [role guide](monitor-role.md). Set `PGPASSFILE` and `FOD_MONITOR_DSN` in the **same shell** used to launch the exporter; never put the password in the DSN.
2. Run `fod-monitor cluster --json`, inspect structure and sample ages. Do not publish raw JSON containing host names or mount paths.
3. Create untracked `config.local.json` using `examples/exporter.example.json` and actual `host_name` / optional `mountpoint`. Historical sessions need not be uniquely distinguishable.
4. Run `python3 exporter.py --config config.local.json --once --verbose 1`. For this stale scenario the expected values were `fod_collector_up 1` and `fod_telemetry_up{slot="client_a"} 0`.
5. Run `python3 exporter.py --config config.local.json --port 9818 --verbose 1`; in a second terminal run `curl --fail http://127.0.0.1:9818/metrics`. Stop only the exporter process started for the test.
6. Run `python3 -m unittest discover -s tests -v`. Do not commit `config.local.json` or raw telemetry.

## Outstanding validation gates

- Running FOD client, fresh samples, transition to `telemetry_up = 1`, counter changes and duplicate **fresh** sessions.
- Real Prometheus integration, production TLS/secret handling, overhead and failure isolation.
- Existing-installation upgrade test. The separate PostgreSQL 18 collector has a different scope and is not qualified by these results.

**Conclusion:** read and HTTP paths worked for the tested stale-session scenario; live-client behavior and production readiness remain unverified.
