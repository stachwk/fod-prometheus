# Changelog

Versions follow independent Semantic Versioning, not FOD release numbers.

## 0.1.0

Initial development release; not production-qualified.

- Read-only FOD session exporter and optional PostgreSQL 18 statistics collector.
- Accept FOD monitor and client versions 3.5.22–3.5.38 independently, with cluster JSON schema 1 and session statistics schema 2.
- Preserve freshness checks, session identity checks, counter baselines and discontinuity handling.
- Document restricted monitoring roles and distributed deployment assumptions.

### Validation

- 40 regression tests and 289 synthetic monitor/client version combinations passed.
- Live FOD monitor 3.5.22 with read-only client 3.5.28 validated using a restricted login.
- Exporter restart and database outage detection validated. Database network and client recovery required manual intervention.

### Limitations

- Mixed-version live workload qualification, full fresh-host deployment and production TLS/authentication qualification remain pending.
- See [compatibility](docs/compatibility.md) for scope and limitations.
