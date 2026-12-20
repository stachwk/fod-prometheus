# First installation: FOD Prometheus exporters

[Home](../README.md) · [Polski](first-install.pl.md) · [Configuration](configuration.md) · [Metric contract](metrics.md)

**Scope:** independent prototype `fod-prometheus 0.1.0` for FOD 3.5.22-3.5.38, plus an **optional** experimental PostgreSQL 18 collector. This walkthrough installs and verifies the exporters; it **does not install FOD, PostgreSQL, or Prometheus server**. First install FOD using [the FOD first-install guide](https://github.com/stachwk/fod-doc/blob/main/docs/first-install.md).

> **Validation status:** Commands were checked against the repository configuration and collector documentation. The full fresh-host sequence has **not** been executed end-to-end. The isolated PostgreSQL 18.7 restricted-login collector test OBS-01D.9D passed, but does not qualify production TLS/authentication or the FOD session exporter.

## 1. Prerequisites and choice of collector

You need Linux, Python **3.9+**, Git, and an accessible checkout of this repository. The exporters use only the Python standard library. For the FOD **session exporter**, you also need a compatible `fod-monitor` executable, an initialized FOD database and read access to the authoritative primary. For the **PostgreSQL collector**, you need `psql` from a compatible PostgreSQL client package and a PostgreSQL **18** server. You can run either or both independently.

```bash
python3 --version
git --version
command -v fod-monitor || echo 'FOD monitor unavailable: skip session exporter'
command -v psql || echo 'psql unavailable: skip PostgreSQL collector'
```

**Stop for the corresponding exporter** if its executable is unavailable. The PostgreSQL collector is not a replacement for the standard `postgres_exporter`.

## 2. Obtain and check the repository

```bash
git clone https://github.com/stachwk/fod-prometheus.git
cd fod-prometheus || exit 1
git status --short --branch
python3 -m unittest discover -s tests -q
```

**Expected:** the checkout is clean and the tests pass. The repository may require access permissions; do not download unknown substitute binaries. No `pip install` is needed for the exporter itself.

## 3. FOD session exporter — configure a real session

First verify the monitor using a dedicated **read-only** PostgreSQL role. See [step-by-step creation of the monitoring role and login](monitor-role.md). Set its actual grants for the installed FOD schema; `pg_monitor` membership alone does not grant FOD table access. Use a protected libpq password file (mode 0600) and validated TLS for remote connections. Do not put credentials in the JSON file or shell arguments.

```bash
export PGPASSFILE=/secure/path/monitor.pgpass
export FOD_MONITOR_DSN="host=primary.example.invalid port=5432 dbname=foddbname user=fod_monitor_login sslmode=verify-full connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
fod-monitor cluster --json
```

Replace placeholders with your environment. The JSON must report the actual `host_name` and, when needed, `mountpoint` for a **single live session**. Do not copy raw output into public issues because it may contain private host or mount information.

Create `config.local.json` in the repository root, using the **actual** selector from the monitor response:

```json
{
  "command": ["fod-monitor", "cluster", "--json"],
  "slots": {
    "client_a": {
      "host_name": "example-client"
    }
  },
  "interval_seconds": 10,
  "timeout_seconds": 5,
  "max_sample_age_seconds": 30
}
```

Replace `example-client`; add `"mountpoint": "/actual/fod/mount"` to the selector if the host has multiple sessions. The alias `client_a` is a non-sensitive Prometheus label. See [all supported keys and limits](configuration.md#fod-session-exporter-configlocaljson).

```bash
python3 -m json.tool config.local.json >/dev/null
python3 exporter.py --config config.local.json --once --verbose 1
```

**Expected:** valid Prometheus text output with `fod_collector_up` and the selected slot's `fod_telemetry_up`. The latter requires one fresh matching session. The first accepted sample is a baseline: cumulative observed counters may be **zero**. If the slot is not healthy, compare the exact selector with `fod-monitor cluster --json` before changing anything.

## 4. FOD session exporter — continuous mode

In terminal A:

```bash
python3 exporter.py --config config.local.json --verbose 1
```

In terminal B, on the **same host**:

```bash
curl --fail http://127.0.0.1:9818/metrics
```

**Expected:** HTTP 200 and Prometheus metrics when a fresh collection is available. The listener binds to `127.0.0.1`; another host cannot scrape it without a separately reviewed access layer. Stop the foreground process with Ctrl+C. A responding HTTP endpoint alone does not establish that all sessions are healthy.

## 5. Optional PostgreSQL 18 collector — separate configuration

This is **not** `config.local.json`. Set libpq variables for the target PostgreSQL 18 server. Use a dedicated account with the minimum permissions required in your installation, a protected password file and appropriate TLS; the isolated OBS-01D.9D test used a restricted role but did not qualify remote TLS.

```bash
cp examples/pg-exporter.example.json pg-exporter.local.json
export PGHOST=primary.example.invalid
export PGPORT=5432
export PGDATABASE=foddbname
export PGUSER=pg_observer
export PGPASSFILE=/secure/path/pg-observer.pgpass
export PGSSLMODE=verify-full
export PGSSLROOTCERT=/secure/path/root-ca.crt
export PGCONNECT_TIMEOUT=3
psql -X -w -Atqc 'SHOW server_version_num'
```

Replace every placeholder, including the CA certificate path. **Expected:** a PostgreSQL 18 version number beginning with `18` (for example `180007`). Do not use a load-balanced endpoint that can silently switch PostgreSQL instances. The checked-in JSON sets `command=["psql"]`, interval 10 seconds and timeout 5 seconds.

```bash
python3 -m json.tool pg-exporter.local.json >/dev/null
python3 pg_exporter.py --config pg-exporter.local.json --once --verbose 1
```

**Expected:** `fod_pg_collector_up 1`, geometry gauges, and available counters. The WAL counter is named **`fod_pg_wal_generated_bytes_total`**, not `fod_pg_wal_bytes_total`. Initial observed counter totals are zero; missing optional metrics are not synthesized as zero.

To serve the PostgreSQL metrics, run in terminal A:

```bash
python3 pg_exporter.py --config pg-exporter.local.json --verbose 1
```

Then, in terminal B:

```bash
curl --fail http://127.0.0.1:9819/metrics
```

**Expected:** PostgreSQL metrics on port **9819**, independent of FOD session metrics on **9818**. Both endpoints are loopback-only.

## 6. Connect Prometheus and verify

If Prometheus runs in the **same network namespace**, use the sample [scrape configuration](../examples/prometheus.example.yml). Adapt its targets to whichever exporters you actually started. For a different host/container, `127.0.0.1` refers to **that** host/container, not the exporter machine. Do not expose the listeners publicly; use a reviewed authenticated/TLS proxy or a controlled scrape topology. Do not combine duplicate PostgreSQL metrics from different exporters.

Check the Prometheus target state and inspect `fod_collector_up` / `fod_pg_collector_up` as appropriate. HTTP reachability is not a substitute for checking collector health and source identity.

## 7. Failure checkpoints

| Symptom | Action |
| --- | --- |
| `fod-monitor` missing | Install a compatible FOD release first; skip session exporter until available. |
| Slot `fod_telemetry_up=0` | Check exact `host_name`, optional `mountpoint`, session freshness and primary-read-only response. |
| JSON config rejected | Validate syntax with `python3 -m json.tool`; check required `slots` and timeout < interval. |
| PostgreSQL collector reports down | Check PostgreSQL 18 version, `psql` authentication, TLS, read-only SQL privileges and command timeout. |
| Metrics missing | Check whether the counter is optional/disabled; do not replace absence with zero. |
| Prometheus cannot scrape | Check port 9818 vs 9819 and loopback/network namespace; do not publish ports without access controls. |

See [configuration](configuration.md), [PG collector semantics](postgresql-collector.md), and [metric contract](metrics.md). Keep passwords, DSNs, private mount paths and raw captures out of Git and public reports.

## 8. Completion criteria

A successful **local smoke test** requires passing unit tests, a working configured `--once` invocation, collector health metrics and a successful scrape from the intended namespace. Continuous operation, restart/recovery, upstream `postgres_exporter` compatibility, production authentication/TLS, access-control review and performance qualification remain separate acceptance gates. Do not label this prototype production-ready solely because the walkthrough succeeds.
