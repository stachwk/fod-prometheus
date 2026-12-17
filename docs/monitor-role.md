# FOD monitoring PostgreSQL role — step-by-step

[Exporter installation](first-install.md) · [Configuration](configuration.md) · [Polski](monitor-role.pl.md)

This guide covers the **FOD session exporter** running `fod-monitor cluster --json`, not the separate PostgreSQL 18 statistics collector. Separate the `fod_observer` **NOLOGIN group role** from the `fod_monitor_login` **LOGIN account**. Never run the exporter as the FOD superuser. The exact complete privileges for `fod-monitor` must be validated against the installed FOD release.

## 1. Verify the primary and schema (read only)

The commands below assume a local `fod-postgres` container, `foddbname` database, and `foduser` administrator; adjust these names to the actual deployment.

```bash
docker exec fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname -Atqc \
  "SELECT current_user, current_database(), current_setting('server_version'), current_setting('block_size'), pg_is_in_recovery();"
docker exec fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname -Atqc \
  "SELECT to_regclass('fod.client_sessions'), to_regclass('fod.monitor_session_stats');"
```

**Expect:** PostgreSQL 18.7/32768 in the reference image, `pg_is_in_recovery()=f`, and both tables present. Stop if the primary or schema is not verified.

## 2. Create the permission role and login account

Run as a privileged database administrator. This changes roles and grants, **not FOD file data**. Existing roles are left untouched by the creation checks: audit existing roles first; the script does not repair unsafe attributes.

```bash
docker exec -i fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname <<'SQL'
-- Group role: cannot log in and has no administrative attributes.
DO $$
BEGIN
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fod_observer') THEN
        CREATE ROLE fod_observer NOLOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
    IF NOT EXISTS (SELECT 1 FROM pg_roles WHERE rolname = 'fod_monitor_login') THEN
        CREATE ROLE fod_monitor_login LOGIN NOSUPERUSER NOCREATEDB NOCREATEROLE NOREPLICATION;
    END IF;
END
$$;

-- Grant access only to the monitoring objects.
GRANT CONNECT ON DATABASE foddbname TO fod_monitor_login;
GRANT USAGE ON SCHEMA fod TO fod_observer;
GRANT SELECT ON TABLE fod.client_sessions, fod.monitor_session_stats TO fod_observer;
GRANT fod_observer TO fod_monitor_login;
SQL
```

The `fod_observer` group role remains **NOLOGIN**. `fod_monitor_login` requires its own password. Do not grant `SUPERUSER`, `pg_read_all_data`, or `pg_monitor` by default.

## 3. Set the password interactively

In a trusted administrative session:

```bash
docker exec -it fod-postgres psql -X -U foduser -d foddbname
```

Inside `psql`:

```text
\password fod_monitor_login
\q
```

`\password` avoids putting the cleartext password in SQL command history. Ensure the intended host authentication method (for example SCRAM) is configured and that `pg_hba.conf` permits only the appropriate exporter source. Do not open access to every address.

## 4. Configure protected libpq credentials

On the exporter host, create `~/.pgpass-fod-monitor` with a single `host:port:database:user:password` line and `chmod 600`. Escape colons and backslashes as required by libpq. Never commit or share the password. Remote connections require certificate-validated TLS (`sslmode=verify-full` and a trusted CA). For local `127.0.0.1:5432`, verify the port points to the correct primary; `verify-full` requires a certificate name matching the host.

```bash
export PGPASSFILE="$HOME/.pgpass-fod-monitor"
export FOD_MONITOR_DSN="host=127.0.0.1 port=5432 dbname=foddbname user=fod_monitor_login connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
```

This DSN is an example **for a trusted local connection only**. Never copy `primary.example.invalid` from sample documentation as a real hostname.

## 5. Validate login, privileges, and monitor output

```bash
psql "host=127.0.0.1 port=5432 dbname=foddbname user=fod_monitor_login" -X -w -v ON_ERROR_STOP=1 -Atqc \
  "SELECT current_user, pg_is_in_recovery(), has_schema_privilege(current_user, 'fod', 'USAGE'), has_table_privilege(current_user, 'fod.client_sessions', 'SELECT'), has_table_privilege(current_user, 'fod.monitor_session_stats', 'SELECT');"
fod-monitor cluster --json > /tmp/fod-monitor-cluster.json
python3 -m json.tool /tmp/fod-monitor-cluster.json >/dev/null
```

**Expect:** `fod_monitor_login|f|t|t|t` and valid JSON. Do not share the raw JSON; it can contain hostnames and mount paths. The two table grants are **not guaranteed** to cover every query executed by `fod-monitor`. For a permission error, inspect the exact missing object and grant only the needed `USAGE`, `SELECT`, or `EXECUTE`. Do not replace least privilege with `SELECT ON ALL TABLES`.

After success, identify actual `host_name` and optional `mountpoint`, then follow [exporter setup](first-install.md#3-fod-session-exporter--discover-real-session-selectors). Initial observed counters may legitimately be zero.

## 6. Audit and decommissioning

```bash
docker exec fod-postgres psql -X -U foduser -d foddbname -Atqc \
  "SELECT rolname, rolcanlogin, rolsuper, rolcreaterole FROM pg_roles WHERE rolname IN ('fod_observer','fod_monitor_login') ORDER BY rolname;"
```

**Expect:** `fod_observer|f|f|f` and `fod_monitor_login|t|f|f`. To decommission, stop the exporter, revoke the account's access, retire the protected password file and only then consider dropping roles after dependency checks. Never remove roles during active monitoring.
