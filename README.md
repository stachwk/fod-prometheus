# fod-prometheus — OBS-01B/C prototype 0.1.0

Independent optional exporter for FOD 3.5.22-3.5.38. It consumes `fod-monitor cluster --json`
(cluster schema 1, session schema 2); FOD, its database schema, lease configuration and
release artifacts remain unchanged. This is a private development bootstrap, not a
production-qualified or publicly licensed release.

## Run locally

**Upgrade:** [step-by-step guide](docs/upgrade-walkthrough.md) · [instrukcja po polsku](docs/upgrade-walkthrough.pl.md).

**First installation:** [step-by-step guide](docs/first-install.md) · [instrukcja po polsku](docs/first-install.pl.md). Start here for prerequisites, configuration, expected outputs and verification of both exporters.

For a complete explanation of `config.local.json`, session selectors,
PostgreSQL connection settings and the separate PG18 collector config,
see the [configuration guide](docs/configuration.md).

Linux, Python 3.9+ (standard library only), compatible `fod-monitor` executable on
PATH, and a connection to the authoritative primary. Run as an unprivileged user.
Copy the example configuration to `config.local.json` (ignored by Git), choose
non-sensitive aliases and exact selectors. If a host has several mounts, use the
mountpoint selector. A configured slot must match exactly one live session.
Never add credentials to the command list or the repository.

See [step-by-step monitoring role setup](docs/monitor-role.md) ([Polski](docs/monitor-role.pl.md)) for the NOLOGIN permission role and separate LOGIN account.

Configure a **dedicated restricted read-only database role**, protected libpq
password file and TLS for remote connections. The administrator must validate the
actual grants for the installed schema; `pg_monitor` alone does not grant SELECT
on FOD tables. The monitor needs only the supported cluster read operations (in
3.5.22, `fod.client_sessions` and `fod.monitor_session_stats` plus scalar source
checks). Do not grant DML, superuser or schema administration rights. Use
`FOD_MONITOR_DSN` to select the expected primary; for example, set the following
in the service environment (replace placeholders, no password in DSN):

```bash
export PGPASSFILE=/secure/path/monitor.pgpass
export FOD_MONITOR_DSN="host=primary.example.invalid port=5432 dbname=foddbname user=fod_monitor_login sslmode=verify-full connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
python3 exporter.py --config config.local.json --once --verbose 1
python3 exporter.py --config config.local.json --verbose 1
```

The exporter requires `primary-read-only` in the monitor response. This is a
session-mode check, not proof of least-privilege grants or a security boundary.
The configured command is trusted local executable code; it runs without a shell.
For Docker, use a separately tested local wrapper with bounded lifetime and a
read-only credential mount; killing the Docker CLI does not necessarily kill a
container. Do not mount the Docker socket into an exporter container. Native
monitor invocation is the initial supported adapter; no image is published here.

In another terminal:

```bash
curl --fail http://127.0.0.1:9818/metrics
```

Use `examples/prometheus.example.yml` with a Prometheus process in the same
network namespace. The endpoint binds only to loopback; remote access, TLS and
authentication would need a separate reviewed deployment. `--once` starts a new
counter baseline, so cumulative output is zero for present counters by design.
Use continuous mode for observing changes. See [metric contract](docs/metrics.md).

## Validation

**FOD session exporter local validation (2026-12-17):** [results and limitations](docs/session-exporter-validation.md) · [wyniki po polsku](docs/session-exporter-validation.pl.md). On lt7300, restricted-role collection, HTTP 200 and 34/34 unit tests passed; both historical session samples were stale, so `fod_collector_up=1` and `fod_telemetry_up=0` were expected. Fresh-client and production qualification remain open.


```bash
python3 -m unittest discover -s tests -v
```

Unit fixtures are synthetic, not a live PostgreSQL test. To validate previously
captured OBS-01A test data locally (never commit raw captures):

```bash
python3 replay_capture.py /path/to/obs-capture --host-a example-client-a --host-b example-client-b --verbose 1
```

The replay expects the baseline/workload/followup samples from the two-host
8 MiB write / 16 MiB read test and validates known byte/persist/error deltas and sample progression for each host.
This is an offline regression, not live exporter performance validation.

## Scope and next steps

- Fixed allowlist of numeric fields, bounded slots and output, one poller.
- No raw mount paths, hostnames, database names, session IDs, DSNs or SQL in metrics.
- No changes to FOD or PostgreSQL settings; do not adjust publisher intervals.
- The first valid sample is a baseline. Counters track observed deltas, not full
  lifetime counts; gaps, session/source changes and resets can omit activity.
- No fabricated p95/p99, cache occupancy, fsync histogram, process memory or PG
  metrics. Integrate external host/PostgreSQL exporters in OBS-01D.
- Live privilege validation, concurrent mount behavior, failure isolation and
  overhead measurements remain required before production.

OBS-01D must follow the [dynamic PostgreSQL block geometry contract](docs/postgresql-geometry.md).

Experimental PG18 supplemental collector: [deployment and semantics](docs/postgresql-collector.md).

### OBS-01D validation status (2026-12-17)

The supplemental collector passed local unit, failure-handling and PostgreSQL
18.7 snapshot tests on an isolated 8 KiB instance. Earlier isolated 32 KiB qualification was reported in OBS-01D testing;
the original test logs remain the source of detailed evidence. Overhead
experiments are summarized in the collector documentation. These results do not qualify the exporter for production.

The original FOD session exporter and supplemental PostgreSQL collector have
separate scopes. PostgreSQL counters are not FOD session counters. In
particular, cluster-wide WAL and I/O activity must not be attributed to an
individual FOD mount or database without additional evidence.

The isolated PostgreSQL 18.7 non-superuser end-to-end invocation passed
(OBS-01D.9D, including 34/34 regression tests). Remaining gates include
upstream postgres_exporter compatibility review, production TLS/authentication,
FOD session exporter privilege qualification and deployment-level validation.
No FOD or PostgreSQL runtime changes are required.

## Compatibility

See [FOD compatibility](docs/compatibility.md) for accepted versions, contracts and validation limits.
