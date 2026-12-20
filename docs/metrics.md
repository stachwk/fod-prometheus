# Metric contract v1 — FOD 3.5.22-3.5.38

Source: `fod-monitor cluster --json`, root schema 1, `cluster.sessions[].stats`
schema 2. Only a read-only session on the primary is accepted. `exporter.py`
contains the exact allowlist with source fields, scaling and HELP descriptions.
No queries are implemented directly in the exporter. Source code is not copied
from the private FOD repository.

## Semantics

All exported counters represent **observed increments since the exporter's
baseline**, not the original session lifetime total. First observation of a
present counter establishes zero observed increments; a missing/invalid field
is omitted, not converted to zero. A repeated sample does not add increments.
On an observed source/session change, invalid/stale sample, missing field or
counter decrease, rebaseline instead of estimating lost work. Accumulated
observed counts survive these changes in memory; exporter restart resets them.
The discontinuity counter records observed baseline interruptions (may increase
multiple times when several fields reset). A successful scrape is not evidence
that the source or every slot is up. Activity between missed/invalid samples
can be lost; do not use these metrics for billing, exact auditing or integrity.

Gauges are sampled values, not maxima over the interval. Sample/heartbeat ages
are reported at collection time and held until the next collection; between
polls they can lag real age. An old cached response is rejected with HTTP 503
if the poller stops updating. A stale/invalid slot emits health only. The sample
age bound is the smaller of configured maximum age and max(15 s, 3 times the
rounded-up publisher interval), evaluated on the server-provided age.

Only administrator-selected `slot` aliases (up to 32) and fixed `operation`
values `read`, `write`, `copy` are exported. Ambiguous or overlapping slot
selectors fail closed. No UID/path/SQL/session identifier labels. The collector
reads at most 2 MiB and accepts at most 128 sessions; larger snapshots are
rejected, not silently truncated. All counters have `_total`, durations are in
seconds (microseconds × 1e-6), byte counts in bytes. Prometheus stores numbers
as floating point, so integer precision is limited for very large totals.

## Primary relationships

| Metric | Source field under stats | Interpretation |
|---|---|---|
| `fod_read_bytes_total` / `fod_write_bytes_total` | read/write.completed_bytes | Logical completed bytes; not physical I/O or proof of durability |
| `fod_tasks_completed_total{operation=...}` | read/write/copy.completed_tasks | Completed logical tasks |
| `fod_tasks_failed_total{operation=...}` | read/write/copy.failed_tasks | Failed logical tasks |
| `fod_tasks_active` / `fod_tasks_queued` | lane.active_tasks / queued_tasks | Local logical task concurrency, not all kernel requests |
| `fod_db_operations_total` | database.operation_count | Repository operation proxy, not SQL count |
| `fod_db_pool_connections_active` / `limit` | database.active_connections / connection_limit | Observed FUSE repository pool, not all PG backends |
| `fod_db_pool_wait_seconds_total` | database.acquisition_wait_micros_total | Cumulative wait; divide by observed acquisition count for mean |
| `fod_persist_copy_seconds_total` | persistence.persist_copy_stage_micros_total | Total COPY stage duration; denominator `fod_persist_copy_stages_total` |
| `fod_persist_merge_seconds_total` | persistence.persist_data_blocks_merge_micros_total | Total merge stage duration; denominator `fod_persist_merge_stages_total` |
| `fod_payload_in_flight_bytes` / `queued_bytes` | persistence.in_flight_bytes / queued_bytes | Process-global logical persist budget; not RSS |
| `fod_heartbeat_failures_total` | database.heartbeat_failures | Repository heartbeat counter; not every lease/fencing failure |
| `fod_telemetry_sample_age_seconds` | session.sample_age_seconds | Source-reported freshness |
| `fod_collector_up` / `fod_telemetry_up` | derived | Valid cluster response / valid configured slot |

## Example PromQL (5-minute windows)

```promql
rate(fod_write_bytes_total[5m]) / 1048576
rate(fod_persist_copy_seconds_total[5m]) / rate(fod_persist_copy_stages_total[5m])
rate(fod_persist_merge_seconds_total[5m]) / rate(fod_persist_merge_stages_total[5m])
fod_db_pool_connections_active / (fod_db_pool_connections_limit > 0)
rate(fod_db_pool_wait_seconds_total[5m]) / rate(fod_db_pool_acquisitions_total[5m])
```

Filter zero denominators (otherwise results can be NaN/Inf). For comparisons,
require sustained collector/slot health, no discontinuities (`increase` or
`resets` of the discontinuity counter), no counter resets, and sufficient fresh
samples over the selected window; suppress uncertain windows. For example,
`rate(fod_write_bytes_total[5m]) and on(job,instance,slot)
(min_over_time(fod_telemetry_up[5m]) == 1) and on(job,instance,slot)
(increase(fod_telemetry_discontinuities_total[5m]) == 0)` is a partial filter,
not proof that no scrape is missing. Also check `up`, `fod_collector_up`,
sample count, age and exporter restart/counter resets.

Correlate COPY with network/CPU, merge with SQL/WAL/I/O, pool wait with PG
backends, and payload with RSS/PSS. Do not sum overlapping durations as if they
were a critical-path trace. No percentiles can be reconstructed from totals.
Effective FOD settings unavailable from the current JSON require a separately
qualified source; don't equate INI values with effective runtime settings.

References: https://prometheus.io/docs/practices/naming/ and
https://prometheus.io/docs/instrumenting/exposition_formats/.

## Complete v1 numeric allowlist

| Metric family | Type | Field under stats | Scale |
|---|---|---|---:|
| `fod_read_bytes_total` | counter | `read.completed_bytes` | 1 |
| `fod_write_bytes_total` | counter | `write.completed_bytes` | 1 |
| `fod_copy_bytes_total` | counter | `copy.completed_bytes` | 1 |
| `fod_db_operations_total` | counter | `database.operation_count` | 1 |
| `fod_db_operation_failures_total` | counter | `database.operation_failures` | 1 |
| `fod_db_pool_connections_active` | gauge | `database.active_connections` | 1 |
| `fod_db_pool_connections_limit` | gauge | `database.connection_limit` | 1 |
| `fod_db_pool_connections_live` | gauge | `database.live_connections` | 1 |
| `fod_db_pool_acquisitions_queued` | gauge | `database.queued_acquisitions` | 1 |
| `fod_db_pool_acquisitions_total` | counter | `database.acquisition_count` | 1 |
| `fod_db_pool_wait_seconds_total` | counter | `database.acquisition_wait_micros_total` | 1e-06 |
| `fod_db_transactions_total` | counter | `database.transaction_count` | 1 |
| `fod_db_transaction_failures_total` | counter | `database.transaction_failures` | 1 |
| `fod_db_transaction_seconds_total` | counter | `database.transaction_micros_total` | 1e-06 |
| `fod_persist_operations_total` | counter | `persistence.persist_operation_count` | 1 |
| `fod_persist_failures_total` | counter | `persistence.persist_operation_failures` | 1 |
| `fod_persist_copy_stages_total` | counter | `persistence.persist_copy_stage_count` | 1 |
| `fod_persist_copy_seconds_total` | counter | `persistence.persist_copy_stage_micros_total` | 1e-06 |
| `fod_persist_merge_stages_total` | counter | `persistence.persist_data_blocks_merge_count` | 1 |
| `fod_persist_merge_seconds_total` | counter | `persistence.persist_data_blocks_merge_micros_total` | 1e-06 |
| `fod_persist_input_bytes_total` | counter | `persistence.persist_input_bytes_total` | 1 |
| `fod_persist_input_rows_total` | counter | `persistence.persist_input_rows_total` | 1 |
| `fod_persist_transaction_seconds_total` | counter | `persistence.persist_transaction_micros_total` | 1e-06 |
| `fod_persist_transactions_total` | counter | `persistence.persist_transaction_count` | 1 |
| `fod_payload_in_flight_bytes` | gauge | `persistence.in_flight_bytes` | 1 |
| `fod_payload_queued_bytes` | gauge | `persistence.queued_bytes` | 1 |
| `fod_payload_reserved_bytes` | gauge | `persistence.reserved_bytes` | 1 |
| `fod_payload_limit_bytes` | gauge | `persistence.in_flight_limit_bytes` | 1 |
| `fod_payload_backpressure_events_total` | counter | `persistence.backpressure_events` | 1 |
| `fod_heartbeat_failures_total` | counter | `database.heartbeat_failures` | 1 |
| `fod_heartbeat_operations_total` | counter | `database.heartbeat_count` | 1 |
| `fod_replica_reads_total` | counter | `database.replica_reads` | 1 |
| `fod_replica_lag_fallbacks_total` | counter | `database.replica_lag_fallbacks` | 1 |
| `fod_replica_pool_pressure_fallbacks_total` | counter | `database.replica_pool_pressure_fallbacks` | 1 |
| `fod_fuse_effective_max_write_bytes` | gauge | `fuse_compatibility.effective_max_write_bytes` | 1 |
| `fod_fuse_effective_max_readahead_bytes` | gauge | `fuse_compatibility.effective_max_readahead_bytes` | 1 |
| `fod_tasks_completed_total` | counter | `read/write/copy.completed_tasks` | 1 |
| `fod_tasks_failed_total` | counter | `read/write/copy.failed_tasks` | 1 |
| `fod_tasks_active` | gauge | `read/write/copy.active_tasks` | 1 |
| `fod_tasks_queued` | gauge | `read/write/copy.queued_tasks` | 1 |
| `fod_tasks_backpressure_events_total` | counter | `read/write/copy.backpressure_events` | 1 |
| `fod_tasks_elapsed_seconds_total` | counter | `read/write/copy.elapsed_micros` | 1e-06 |
| `fod_collector_up` | gauge | derived | 1 |
| `fod_collector_duration_seconds` | gauge | collector monotonic elapsed | 1 |
| `fod_telemetry_up` | gauge | derived per slot | 1 |
| `fod_telemetry_sample_age_seconds` | gauge | session.sample_age_seconds (outside stats) | 1 |
| `fod_heartbeat_age_seconds` | gauge | session.heartbeat_age_seconds (outside stats) | 1 |
| `fod_telemetry_publish_interval_seconds` | gauge | publish_interval_millis | 0.001 |
| `fod_telemetry_discontinuities_total` | counter | exporter-derived per slot | 1 |

## PostgreSQL integration (planned)

The supplemental collector and upstream exporter qualification must follow the
[dynamic PostgreSQL block geometry contract](postgresql-geometry.md).
The FOD-only v1 allowlist above is unchanged.
