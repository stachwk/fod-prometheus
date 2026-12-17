# OBS-01D — Dynamic PostgreSQL block geometry

Status: experimental supplemental collector implemented; isolated PostgreSQL
18.7 8 KiB live-snapshot qualification completed on 2026-12-17.
Earlier 32 KiB qualification was reported in OBS-01D work; upstream
exporter and production deployment qualification remain open.
Applies to the supplemental PostgreSQL collector, upstream postgres_exporter
qualification, recording rules, dashboards and later PGOPT-01 benchmarks.
The FOD 3.5.22 runtime and existing FOD exporter are unchanged.

## Geometry discovery

Read the geometry from the actual PostgreSQL connection being sampled:

```sql
SELECT current_setting('server_version_num')::integer AS server_version_num,
       current_setting('block_size')::bigint AS block_size_bytes,
       current_setting('wal_block_size')::bigint AS wal_block_size_bytes,
       pg_size_bytes(current_setting('wal_segment_size')) AS wal_segment_size_bytes;
```

Discover on connection establishment and revalidate on reconnect or target
change. Obtain geometry and dependent counters from the same server, preferably
in the same read-only collection transaction. Do not mix primary and replica
samples. Use a configured stable target alias, not raw server addresses.
Reject invalid or unavailable geometry for dependent conversions; do not fall
back to 8192 or 32768. Expose collection health and omit affected metrics.
Do not reset database statistics. Handle stats resets and target changes
without producing false deltas across different sources.

## Units and conversion

| Source | Conversion to bytes |
|---|---|
| pg_stat_database.blks_read, blks_hit | count × current block_size (logical buffer volume, not physical storage I/O) |
| pg_stat_checkpointer.buffers_written | count × current block_size |
| pg_stat_bgwriter.buffers_clean | count × current block_size |
| PostgreSQL 18 pg_stat_io.read_bytes, write_bytes, extend_bytes | already bytes; no multiplication |
| pg_stat_wal.wal_bytes | already bytes |
| pg_settings numeric values | interpret the actual unit, including its numeric prefix (e.g. 32kB); never assume the unit is blocks |

For older PostgreSQL releases, qualify view/column availability and units
separately before enabling a metric. An operation count is not necessarily a
block count. Do not infer bytes from operation counts without a documented
per-operation size. Preserve NULL for unsupported statistics; zero is a
measured value, not a substitute for missing data. I/O durations reported in
milliseconds must be converted to seconds. Timing disabled or unavailable
must not be presented as evidence of zero latency.

Keep FOD storage block size, PostgreSQL data block size, WAL block size,
WAL segment size and Linux page size independent.

## Proposed geometry gauges

- `fod_pg_block_size_bytes`
- `fod_pg_wal_block_size_bytes`
- `fod_pg_wal_segment_size_bytes`

These names are implemented in the separate experimental PG18 collector,
not the original FOD-only exporter. See [collector documentation](postgresql-collector.md).
Use a bounded target alias if collecting several PostgreSQL servers.

## Acceptance gates

1. Synthetic conversion tests for data block sizes 1024, 2048, 4096, 8192,
   16384 and 32768 bytes. For 100 blocks the corresponding expected volumes
   are 102400, 204800, 409600, 819200, 1638400 and 3276800 bytes.
2. Independent WAL geometry tests; direct byte counters must remain unchanged.
3. Test missing/invalid geometry, NULL statistics, unknown units, reconnect,
   source switch and statistics reset. No fixed-size fallback.
4. Pin the upstream postgres_exporter version and audit each enabled metric
   and recording rule for hard-coded block-size conversions. Compare actual
   exported values against SQL on isolated standard 8 KiB and custom 32 KiB
   PostgreSQL instances. A failing metric must be disabled or replaced with a
   qualified dynamic conversion; do not silently publish incorrect bytes.
5. Validate PostgreSQL 18 pg_stat_io direct byte fields and timing availability.
   Keep database-specific and cluster-wide counters distinct.
6. Verify read-only least-privilege collection, bounded cost, and consistent
   target attribution before enabling dashboards.

## Acceptance status (2026-12-17)

Synthetic geometry and reset tests passed. A live PostgreSQL 18.7
8 KiB snapshot was checked against the supplemental collector's
conversion logic, including direct byte counters, database block
conversions, WAL geometry and I/O timing units. Earlier isolated
32 KiB validation was also reported.

These results apply to the supplemental collector, not automatically
to upstream postgres_exporter, dashboards or recording rules.
Upstream metric compatibility and complete restricted-account
deployment remain open. No production qualification is claimed.

No PostgreSQL setting, FOD release artifact or heartbeat interval is changed
by this requirement. Do not declare the complete OBS-01D integration
compatible until the remaining acceptance gates have been exercised.
