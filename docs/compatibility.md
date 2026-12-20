# FOD compatibility

## Supported contract

| Component | Accepted value |
|---|---|
| FOD monitor version | 3.5.22-3.5.38 |
| FOD client version | 3.5.22-3.5.38 |
| Cluster JSON schema | 1 |
| Session statistics schema | 2 |
| Source role | primary-read-only |

Monitor and client versions are validated independently.

Mixed versions within the accepted range are supported
by the exporter validation logic.

Unknown versions and schemas remain rejected.

## Validation evidence

- Source comparison: FOD v3.5.22 (86964c4f)
  through FOD 3.5.38 (8ca62398).
- No changes in the rust_monitor module between
  these two revisions.
- Unit regression suite: 40 tests passed.
- Synthetic compatibility matrix: 289 monitor/client
  version combinations passed.
- Counter baseline and delta verified for each combination.
- Existing freshness, source and session checks preserved.

## Limitations

Synthetic compatibility tests are not equivalent to
runtime qualification of every FOD release.

Live workload validation with mixed-version read-write
and read-only clients remains pending.

Production qualification is not claimed.

PostgreSQL collector compatibility is independent of
the FOD session exporter.
