# Configuration guide

New installation? Follow the [English step-by-step guide](first-install.md) or
[Polish walkthrough](first-install.pl.md) before using this parameter reference.

This guide covers the independent FOD session exporter (`config.local.json`)
and the experimental PostgreSQL 18 supplemental collector
(`pg-exporter.local.json`). They have separate configuration formats.

## FOD session exporter: `config.local.json`

Create `config.local.json` in the repository root. Replace the example
host names and mountpoint with exact values from your environment.

```json
{
  "command": ["fod-monitor", "cluster", "--json"],
  "slots": {
    "lt7300": {
      "host_name": "lt7300"
    },
    "e6220_data": {
      "host_name": "e6220",
      "mountpoint": "/mnt/fod"
    }
  },
  "interval_seconds": 10,
  "timeout_seconds": 5,
  "max_sample_age_seconds": 30
}
```

The mountpoint above is illustrative, not a discovered value.
`slots` is required. Each selector must match **exactly one** live session
in the `fod-monitor cluster --json` response. When a host has multiple
mounts, include `mountpoint` to distinguish them. Slot aliases are
Prometheus labels and must not contain secrets or sensitive paths.

### FOD configuration parameters

| Key | Required | Default | Meaning and constraints |
|---|---|---|---|
| `command` | No | `["fod-monitor","cluster","--json"]` | Executable and argument array, without a shell; 1–64 nonempty strings, each at most 4096 characters |
| `slots` | Yes | None | Map of 1–128 aliases to session selectors |
| `slots.<alias>` | Yes | None | Alias matching `[a-zA-Z0-9_-]{1,48}`; appears in metric labels |
| `slots.<alias>.host_name` | Yes | None | Nonempty, exact session host name |
| `slots.<alias>.mountpoint` | No | None | Nonempty, exact session mountpoint; useful when several mounts share a host |
| `interval_seconds` | No | `10` | Integer polling interval, 5–300 seconds |
| `timeout_seconds` | No | `5` | Integer command timeout, at least 1 second and strictly less than the interval |
| `max_sample_age_seconds` | No | `30` | Integer maximum accepted telemetry age, 15–300 seconds |

The `host_name` and `mountpoint` selector values must be nonempty strings
(up to 4096 characters). The selector accepts no other keys. A valid JSON
document can still contain selectors that match no session or multiple sessions;
inspect the live monitor output rather than guessing.

### PostgreSQL connection for `fod-monitor`

The main exporter invokes `fod-monitor`. Its database connection is selected
using the service environment, **not** JSON fields in `config.local.json`.

```bash
export PGPASSFILE=/secure/path/monitor.pgpass
export FOD_MONITOR_DSN="host=primary.example.invalid port=5432 dbname=foddbname user=fod_monitor_login sslmode=verify-full connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
```

Follow the [dedicated role and login setup](monitor-role.md) ([Polski](monitor-role.pl.md)). The NOLOGIN `fod_observer` role is not itself a login account; connect as `fod_monitor_login` after granting membership. Use a dedicated restricted read-only role, a protected libpq password file
and certificate validation for remote connections. Do not put credentials
in command arguments or committed configuration. The required grants depend
on the installed FOD schema: `pg_monitor` membership alone does not grant
access to FOD tables. The monitor requires supported cluster read operations,
including `fod.client_sessions` and `fod.monitor_session_stats` in FOD 3.5.22.

### Validate and run

```bash
python3 -m json.tool config.local.json >/dev/null
fod-monitor cluster --json
python3 exporter.py --config config.local.json --once --verbose 1
python3 exporter.py --config config.local.json --verbose 1
```

The last two commands are alternatives: `--once` prints one sample and exits;
without it, the exporter serves metrics continuously at
`http://127.0.0.1:9818/metrics`. Run the continuous command in one terminal
and query the endpoint in another:

```bash
curl --fail http://127.0.0.1:9818/metrics
```

The first valid sample establishes a counter baseline; exported observed
counter totals start at zero. `fod_collector_up` reflects collection health,
while per-slot `fod_telemetry_up` requires exactly one fresh supported session.
An HTTP response does not imply every optional metric is present.

## PostgreSQL 18 supplemental collector: `pg-exporter.local.json`

This separate exporter does **not** use `slots` or `FOD_MONITOR_DSN`.
Start with the checked-in example:

```bash
cp examples/pg-exporter.example.json pg-exporter.local.json
```

Its JSON contents are:

```json
{
  "command": ["psql"],
  "interval_seconds": 10,
  "timeout_seconds": 5
}
```

| Key | Required | Default | Meaning and constraints |
|---|---|---|---|
| `command` | No | `["psql"]` | Executable and optional arguments; no shell |
| `interval_seconds` | No | `10` | Integer polling interval, 5–300 seconds |
| `timeout_seconds` | No | `5` | Integer command timeout, at least 1 and strictly less than the interval |

Configure the PostgreSQL target with standard libpq variables such as
`PGHOST`, `PGPORT`, `PGDATABASE`, `PGUSER`, `PGPASSFILE`,
`PGCONNECT_TIMEOUT` and appropriate TLS settings. One exporter process
samples one target. Do not use a load-balanced DSN that can switch servers.

```bash
python3 -m json.tool pg-exporter.local.json >/dev/null
python3 pg_exporter.py --config pg-exporter.local.json --once --verbose 1
python3 pg_exporter.py --config pg-exporter.local.json --verbose 1
```

The last two commands are alternatives. Continuous mode exposes
`http://127.0.0.1:9819/metrics` on loopback. This collector supports
PostgreSQL 18 only, and production least-privilege deployment qualification
remains outstanding.

## Common mistakes and security

- Using a host name or mountpoint different from the monitor's actual response.
- Selecting multiple live sessions with one slot.
- Setting `timeout_seconds` equal to or above `interval_seconds`.
- Confusing `config.local.json` with `pg-exporter.local.json`.
- Embedding passwords in JSON, Git history, command arguments or labels.
- Treating observed counter totals as PostgreSQL/FOD lifetime totals.
- Assuming HTTP availability proves that every metric is valid.
- Exposing loopback-only endpoints without a reviewed access layer.

Neither exporter requires modifying FOD or PostgreSQL server settings.
See [collector semantics](postgresql-collector.md) and
[metric contract](metrics.md) for additional limitations.
