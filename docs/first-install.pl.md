# Pierwsza instalacja fod-prometheus — krok po kroku

[README](../README.md) · [English](first-install.md) · [Konfiguracja](configuration.md) · [Metryki](metrics.md)

**Zakres:** prototyp `fod-prometheus 0.1.0` dla FOD 3.5.22-3.5.38 i **opcjonalny** kolektor PostgreSQL 18. Ten przewodnik uruchamia eksportery, ale **nie instaluje FOD, PostgreSQL ani serwera Prometheus**. Najpierw zainstaluj FOD według [instrukcji instalacji FOD](https://github.com/stachwk/fod-doc/blob/main/docs/first-install.pl.md).

> **Stan weryfikacji:** polecenia porównano z kodem, konfiguracją i dokumentacją repozytorium. Całego scenariusza nie wykonano jeszcze od początku na czystym hoście. Izolowany test kolektora PostgreSQL 18.7 z kontem ograniczonym (OBS-01D.9D) przeszedł, ale nie potwierdza produkcyjnego TLS ani uprawnień eksportera sesji FOD.

## 1. Sprawdź wymagania i wybierz eksporter

Potrzebujesz Linuksa, Pythona **3.9+**, Git i dostępu do repozytorium. Eksportery korzystają tylko ze standardowej biblioteki Pythona. Eksporter **sesji FOD** wymaga dodatkowo zgodnego `fod-monitor`, zainicjalizowanej bazy FOD i odczytu z głównego PostgreSQL. Osobny **kolektor PostgreSQL** wymaga klienta `psql` i serwera PostgreSQL **18**. Można uruchomić jeden albo oba.

```bash
python3 --version
git --version
command -v fod-monitor || echo 'Brak fod-monitor: pomin eksporter sesji'
command -v psql || echo 'Brak psql: pomin kolektor PostgreSQL'
```

**Nie przechodź dalej z danym eksporterem**, jeśli brakuje jego programu. Kolektor PG18 nie zastępuje standardowego `postgres_exporter`.

## 2. Pobierz repozytorium i uruchom testy

```bash
git clone https://github.com/stachwk/fod-prometheus.git
cd fod-prometheus || exit 1
git status --short --branch
python3 -m unittest discover -s tests -q
```

**Oczekiwany wynik:** czyste repozytorium i zaliczone testy. Repozytorium może wymagać uprawnień dostępu. Sam eksporter nie wymaga `pip install`.

## 3. Eksporter sesji FOD — ustal prawdziwy identyfikator sesji

Użyj osobnego konta PostgreSQL z prawem **tylko do odczytu**, z uprawnieniami sprawdzonymi dla konkretnego schematu FOD. [Utworzenie roli i konta monitoringu — krok po kroku](monitor-role.pl.md). Samo `pg_monitor` nie zapewnia dostępu do tabel FOD. Hasło trzymaj w pliku libpq z uprawnieniami 0600, a połączenia zdalne zabezpiecz weryfikowanym TLS. Nie zapisuj haseł w JSON ani argumentach poleceń.

```bash
export PGPASSFILE=/secure/path/monitor.pgpass
export FOD_MONITOR_DSN="host=primary.example.invalid port=5432 dbname=foddbname user=fod_monitor_login sslmode=verify-full connect_timeout=3 options='-c default_transaction_read_only=on -c statement_timeout=3000 -c lock_timeout=1000'"
fod-monitor cluster --json
```

Zastąp przykładowe wartości rzeczywistymi. W wyniku odczytaj dokładne `host_name`, a przy wielu montowaniach także `mountpoint`. Nie publikuj surowego JSON — może zawierać prywatne nazwy hostów i ścieżki.

Utwórz w katalogu repozytorium plik `config.local.json`:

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

**Zmień `example-client`** na wartość z rzeczywistej odpowiedzi `fod-monitor`. Jeśli host ma kilka sesji, dodaj do selektora `"mountpoint": "/rzeczywista/sciezka"`. `client_a` to niesekretna etykieta metryk. Wszystkie opcje opisuje [konfiguracja](configuration.md#fod-session-exporter-configlocaljson).

```bash
python3 -m json.tool config.local.json >/dev/null
python3 exporter.py --config config.local.json --once --verbose 1
```

**Oczekiwany wynik:** metryki Prometheus, w tym `fod_collector_up` i `fod_telemetry_up` dla wybranego slotu. `fod_telemetry_up` wymaga jednej aktualnej, zgodnej sesji. Pierwsza próbka ustanawia punkt odniesienia, dlatego liczniki mogą wynosić **zero**. Jeśli slot nie działa, sprawdź selektor w odpowiedzi monitora.

## 4. Eksporter sesji — działanie ciągłe

W terminalu A:

```bash
python3 exporter.py --config config.local.json --verbose 1
```

W terminalu B na **tym samym hoście**:

```bash
curl --fail http://127.0.0.1:9818/metrics
```

**Oczekiwany wynik:** HTTP 200 i metryki po poprawnym odczycie. Usługa nasłuchuje tylko na `127.0.0.1`; inny host nie ma bezpośredniego dostępu. Zakończ proces przez Ctrl+C. Sam HTTP 200 nie oznacza poprawności wszystkich sesji.

## 5. Opcjonalny kolektor PostgreSQL 18 — osobna konfiguracja

To **inny** plik niż `config.local.json`. Skonfiguruj zmienne libpq dla konkretnego serwera PostgreSQL 18. Użyj dedykowanego konta o minimalnych uprawnieniach, chronionego pliku z hasłem i właściwego TLS. Test OBS-01D.9D nie obejmował zdalnego uwierzytelniania TLS.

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

Podmień wszystkie wartości przykładowe. **Oczekiwany wynik:** numer wersji PostgreSQL 18, np. `180007`. Nie używaj adresu równoważącego ruch między różnymi instancjami. Przykładowy JSON ma `command=["psql"]`, interwał 10 sekund i timeout 5 sekund.

```bash
python3 -m json.tool pg-exporter.local.json >/dev/null
python3 pg_exporter.py --config pg-exporter.local.json --once --verbose 1
```

**Oczekiwany wynik:** `fod_pg_collector_up 1`, metryki geometrii i dostępne liczniki. Właściwa nazwa licznika WAL to **`fod_pg_wal_generated_bytes_total`**, a nie `fod_pg_wal_bytes_total`. Pierwszy odczyt liczników daje zerową bazę; brakujące metryki opcjonalne nie są sztucznie zerowane.

W terminalu A:

```bash
python3 pg_exporter.py --config pg-exporter.local.json --verbose 1
```

W terminalu B:

```bash
curl --fail http://127.0.0.1:9819/metrics
```

**Oczekiwany wynik:** metryki PostgreSQL na porcie **9819**. Metryki sesji FOD działają niezależnie na **9818**. Oba serwery nasłuchują lokalnie.

## 6. Podłącz Prometheus

Jeżeli serwer Prometheus działa w **tej samej przestrzeni sieciowej**, użyj przykładu [konfiguracji scrape](../examples/prometheus.example.yml) i dostosuj cele do uruchomionych eksporterów. W innym kontenerze lub hoście `127.0.0.1` wskazuje **ten** kontener lub host, nie komputer eksportera. Nie udostępniaj portów publicznie bez sprawdzonej warstwy dostępu. Nie sumuj równoważnych liczników z różnych eksporterów.

Sprawdź stan celu w Prometheus oraz `fod_collector_up` i/lub `fod_pg_collector_up`. Dostępność HTTP nie dowodzi zdrowia źródła danych.

## 7. Najczęstsze problemy

| Objaw | Co sprawdzić |
| --- | --- |
| Brak `fod-monitor` | Najpierw zainstaluj zgodną wersję FOD; na razie pomiń eksporter sesji. |
| `fod_telemetry_up=0` | Dokładne `host_name`, `mountpoint`, aktualność sesji i odpowiedź primary-read-only. |
| Błąd konfiguracji JSON | `python3 -m json.tool`, obowiązkowe `slots`, timeout mniejszy niż interwał. |
| `fod_pg_collector_up=0` | PostgreSQL 18, uwierzytelnianie `psql`, TLS, odczyt SQL, timeout. |
| Brak niektórych metryk | Sprawdź, czy są opcjonalne lub wyłączone; nie zastępuj braku zerem. |
| Prometheus nie pobiera metryk | Port 9818/9819, loopback i przestrzeń sieciowa; nie otwieraj portów bez kontroli dostępu. |

Więcej: [konfiguracja](configuration.md), [semantyka PG18](postgresql-collector.md), [kontrakt metryk](metrics.md). Nie umieszczaj w Git haseł, DSN, prywatnych ścieżek ani surowych danych testowych.

## 8. Kryterium zakończenia

**Lokalny test instalacyjny** jest zaliczony, gdy testy jednostkowe przechodzą, `--once` zwraca prawidłowe metryki, status kolektora jest poprawny, a zapytanie HTTP działa w odpowiedniej przestrzeni sieciowej. Długotrwałe działanie, restart, zgodność z `postgres_exporter`, produkcyjny TLS, uprawnienia i wpływ na wydajność wymagają osobnych testów. Pomyślna instalacja nie oznacza kwalifikacji produkcyjnej.
