# Step-by-step fod-prometheus upgrade

[First installation](first-install.md) · [Configuration](configuration.md) · [Polski](upgrade-walkthrough.pl.md)

**Scope:** upgrade the independent FOD session exporter and/or optional PostgreSQL 18 collector. This does **not** upgrade FOD, its database schema, or PostgreSQL. This is a prototype; the full upgrade procedure has **not** been validated end-to-end on an existing installation. For FOD itself see the [separate upgrade guide](https://github.com/stachwk/fod-doc/blob/main/docs/upgrade-walkthrough.md).

## 1. Inventory before changes

```bash
cd ~/git/fod-prometheus || exit 1
git status --short --branch
git log -1 --oneline
python3 --version
python3 -m unittest discover -s tests -q
```

**Expect:** clean working tree and passing tests. **STOP** if local modifications exist; inspect rather than overwrite them. Record the current commit, process/service configuration, Prometheus targets, `fod-monitor` version, PostgreSQL version and whether one or both exporters run.

## 2. Preserve configuration and rollback reference

Securely back up `config.local.json`, `pg-exporter.local.json` if present, systemd/supervisor settings and protected libpq credentials. Never commit secrets or expose them in logs. Record the previous revision:

```bash
git rev-parse HEAD
git status --porcelain
```

Confirm that the previous revision and configuration can be restored **without changing FOD or PostgreSQL**. Check new metric names, labels, units and the expected `fod-monitor` JSON schema against existing dashboards and recording rules. **STOP** if they are incompatible until an explicit migration is planned.

## 3. Stop only the exporters

Stop the foreground processes with Ctrl+C or the appropriate systemd/supervisor service. Do **not** stop PostgreSQL or unmount FOD. Avoid concurrent processes binding the same port.

```bash
ss -ltn '( sport = :9818 or sport = :9819 )'
```

**Expect:** no old exporter listeners on 9818 or 9819. If one remains, **STOP** and identify its owner.

## 4. Review and fetch the approved revision

```bash
cd ~/git/fod-prometheus || exit 1
git fetch origin
git diff --stat HEAD..origin/main
git log --oneline HEAD..origin/main
```

Review changes before deployment. For an approved `main` update **while already on `main`**:

```bash
git pull --ff-only origin main
```

Do not use `git reset --hard`, `git clean -fd`, or unreviewed merges. For pinned installations use the previously approved commit/tag instead.

## 5. Run regression and configuration checks

```bash
python3 -m unittest discover -s tests -q
test ! -f config.local.json || python3 -m json.tool config.local.json >/dev/null
test ! -f pg-exporter.local.json || python3 -m json.tool pg-exporter.local.json >/dev/null
git status --short --branch
```

**Expect:** passing tests, valid JSON and no unexpected changes. Check `slots`, intervals, timeouts and libpq credentials using the [configuration reference](configuration.md). Do not change FOD publisher or PostgreSQL runtime settings as part of this upgrade.

## 6. Validate one-shot collection and continuous scraping

For the configured FOD session exporter:

```bash
python3 exporter.py --config config.local.json --once --verbose 1
```

For the configured PostgreSQL 18 collector:

```bash
python3 pg_exporter.py --config pg-exporter.local.json --once --verbose 1
```

**Expect:** `fod_collector_up 1` and/or `fod_pg_collector_up 1`. Initial observed counter totals may be zero due to the baseline. **STOP** for connection, permissions or collector-health failures.

Restart exporters using the **existing approved process manager**, then check on the exporter host:

```bash
curl --fail http://127.0.0.1:9818/metrics
curl --fail http://127.0.0.1:9819/metrics
```

Check only the exporters actually enabled. **Expect:** HTTP response, healthy collector series and expected labels; also verify Prometheus targets, dashboards and alerts. Both endpoints remain loopback-only.

## 7. Rollback and completion

On failed regression or changed metric semantics: stop the new process, restore the **recorded prior commit** and protected configuration, rerun tests and restart through the previous process manager. Do not roll back FOD/PostgreSQL to undo an exporter change. Do not delete local files or secrets; use a separate checkout or controlled checkout of an approved ref.

**PASS only when:** regression, one-shot collection, continuous scrape, labels/counters and alert rules all pass without unexpected modifications. Production TLS, least-privilege grants and long-running stability are separate acceptance requirements.
