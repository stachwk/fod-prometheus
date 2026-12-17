# Konto monitoringu FOD w PostgreSQL — instrukcja

[Instalacja eksportera](first-install.pl.md) · [Konfiguracja](configuration.md) · [English](monitor-role.md)

Ta instrukcja dotyczy **eksportera sesji FOD** korzystającego z `fod-monitor cluster --json`, nie osobnego kolektora statystyk PostgreSQL 18. Pokazuje rozdzielenie roli uprawnień `fod_observer` (`NOLOGIN`) i konta `fod_monitor_login` (`LOGIN`). **Nie używaj `foduser` (SUPERUSER) jako konta eksportera.** Przykład sprawdzono pod kątem składni i zasad uprawnień; pełna lista obiektów odczytywanych przez `fod-monitor` musi zostać zweryfikowana testem na konkretnej wersji FOD.

## 1. Zweryfikuj bazę i primary (tylko odczyt)

Przykład dla lokalnego kontenera `fod-postgres` z bazą `foddbname` i administratorem `foduser`. **Zastąp nazwy zgodnie z własnym środowiskiem.** Nie kopiuj tego polecenia do nieznanej instancji.

```bash
docker exec fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname -Atqc \
  "SELECT current_user, current_database(), current_setting('server_version'), current_setting('block_size'), pg_is_in_recovery();"
docker exec fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname -Atqc \
  "SELECT to_regclass('fod.client_sessions'), to_regclass('fod.monitor_session_stats');"
```

**Oczekiwane:** PostgreSQL 18.7/32768 dla referencyjnego obrazu, `pg_is_in_recovery()=f`, obie tabele istnieją. Przerwij, jeśli nie rozpoznajesz instancji lub schematu.

## 2. Utwórz rolę uprawnień i konto logowania

Uruchom jako uprawniony administrator bazy. Polecenia nie modyfikują danych użytkowników FOD, ale **zmieniają role i GRANT**, więc wymagają świadomej zgody administratora. Blok `DO` tworzy role tylko jeśli ich jeszcze nie ma; istniejące role należy wcześniej audytować — skrypt **nie koryguje** ich niebezpiecznych atrybutów.

```bash
docker exec -i fod-postgres psql -X -v ON_ERROR_STOP=1 -U foduser -d foddbname <<'SQL'
-- Rola grupowa: brak logowania, brak uprawnien administracyjnych.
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

-- Uprawnienia tylko do potrzebnych obiektow FOD.
GRANT CONNECT ON DATABASE foddbname TO fod_monitor_login;
GRANT USAGE ON SCHEMA fod TO fod_observer;
GRANT SELECT ON TABLE fod.client_sessions, fod.monitor_session_stats TO fod_observer;
GRANT fod_observer TO fod_monitor_login;
SQL
```

**Ważne:** istniejąca rola `fod_observer` z poprzednich kroków pozostaje `NOLOGIN`. Konto `fod_monitor_login` wymaga osobnego hasła. **Nie** nadawaj `SUPERUSER`, `pg_read_all_data` ani automatycznie `pg_monitor`.

## 3. Ustaw hasło bez umieszczania go w poleceniu

Wykonaj interaktywnie w zaufanej sesji administracyjnej:

```bash
docker exec -it fod-postgres psql -X -U foduser -d foddbname
```

W otwartym `psql`:

```text
\password fod_monitor_login
\q
```

`\password` pyta o hasło bez wpisywania go do historii poleceń SQL. Przed tym krokiem upewnij się, że serwer i klient obsługują wymagany sposób uwierzytelniania (np. SCRAM) i że odpowiednia reguła `pg_hba.conf` dopuszcza połączenie z hosta eksportera. Nie rozszerzaj `pg_hba.conf` na wszystkie adresy.

## 4. Przygotuj plik hasła i DSN eksportera

Na hoście eksportera utwórz chroniony plik libpq `~/.pgpass-fod-monitor` z **jedną linią** w formacie `host:port:database:user:password`; zabezpiecz go `chmod 600`. Jeśli hasło zawiera `:` lub `\\`, zastosuj reguły escapingu libpq. Nie zapisuj hasła w Git, logach ani w wiadomościach. Dla połączeń zdalnych zastosuj `sslmode=verify-full` i poprawny certyfikat CA. Dla lokalnego połączenia `127.0.0.1:5432` upewnij się, że port należy do właściwego PostgreSQL; `verify-full` wymaga nazwy zgodnej z certyfikatem, nie przypadkowego IP.

```bash
export PGPASSFILE="$HOME/.pgpass-fod-monitor"
export FOD_MONITOR_DSN="host=127.0.0.1 port=5432 dbname=foddbname user=fod_monitor_login connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
```

**To przykład wyłącznie dla zaufanego lokalnego połączenia.** Zdalne wdrożenie wymaga zweryfikowanego TLS. **Nie kopiuj** z innych instrukcji `primary.example.invalid` — to nieistniejąca nazwa przykładowa.

## 5. Sprawdź rzeczywiste uprawnienia i dane

```bash
psql "host=127.0.0.1 port=5432 dbname=foddbname user=fod_monitor_login" -X -w -v ON_ERROR_STOP=1 -Atqc \
  "SELECT current_user, pg_is_in_recovery(), has_schema_privilege(current_user, 'fod', 'USAGE'), has_table_privilege(current_user, 'fod.client_sessions', 'SELECT'), has_table_privilege(current_user, 'fod.monitor_session_stats', 'SELECT');"
fod-monitor cluster --json > /tmp/fod-monitor-cluster.json
python3 -m json.tool /tmp/fod-monitor-cluster.json >/dev/null
```

**Oczekiwane:** `fod_monitor_login|f|t|t|t` oraz poprawny JSON. Nie publikuj surowego pliku: może zawierać nazwy hostów i ścieżki. Sam dostęp do dwóch tabel **nie gwarantuje**, że wszystkie zapytania `fod-monitor` się powiodą; w przypadku `permission denied` ustal dokładny brakujący obiekt z implementacji/diagnostyki i nadaj wyłącznie potrzebne `USAGE`, `SELECT` lub `EXECUTE`. Nie zastępuj tego szerokim `GRANT SELECT ON ALL TABLES`.

Po udanym odczycie ustal rzeczywiste `host_name` i opcjonalnie `mountpoint`, a następnie wykonaj [konfigurację eksportera](first-install.pl.md#3-eksporter-sesji-fod--ustal-prawdziwy-identyfikator-sesji). Pierwsza próbka liczników jest bazą; wartość zero może być prawidłowa.

## 6. Audyt i wycofanie

```bash
docker exec fod-postgres psql -X -U foduser -d foddbname -Atqc \
  "SELECT rolname, rolcanlogin, rolsuper, rolcreaterole FROM pg_roles WHERE rolname IN ('fod_observer','fod_monitor_login') ORDER BY rolname;"
```

**Oczekiwane:** `fod_observer|f|f|f` i `fod_monitor_login|t|f|f`. Jeśli instalacja nie będzie używana, zatrzymaj eksporter, odwołaj dostęp konta, usuń chroniony plik hasła zgodnie z polityką sekretów i dopiero potem rozważ usunięcie ról po sprawdzeniu zależności. Nie usuwaj ról w trakcie działającego monitoringu.
