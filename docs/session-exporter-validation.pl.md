# Walidacja eksportera sesji FOD — lt7300 (2026-12-17)

[English](session-exporter-validation.md) · [Konfiguracja](configuration.md) · [Konto monitoringu](monitor-role.pl.md)

## Zakres i środowisko

To zapis **lokalnej walidacji eksportera sesji**, nie kwalifikacja produkcyjna. Test przeprowadzono na laptopie `lt7300` z `fod-monitor FOD 3.5.22`, lokalnym PostgreSQL 18.7 (baza `foddbname`, kontener `fod-postgres`) i Pythonem 3.13.7. Nie zmieniano danych FOD, schematu, lease, ustawień PostgreSQL ani kodu eksportera.

- Konto `fod_monitor_login` (LOGIN, bez SUPERUSER) odziedziczyło ograniczone uprawnienia roli `fod_observer` (NOLOGIN): `CONNECT`, `USAGE` schematu `fod`, `SELECT` na `fod.client_sessions` i `fod.monitor_session_stats`.
- Połączenie TCP przez `127.0.0.1:5432` i plik `PGPASSFILE` działało bez interaktywnego podawania hasła. `fod-monitor cluster --json` zwrócił poprawny JSON.
- Struktura odpowiedzi: `schema_version`, `fod_version`, `generated_unix_seconds`, `cluster`; w `cluster`: `source`, `summary`, `sessions`.

## Wyniki

| Kontrola | Wynik |
|---|---|
| Odczyt monitora przy ograniczonych uprawnieniach | PASS |
| `exporter.py --once` | PASS |
| `GET http://127.0.0.1:9818/metrics` | HTTP 200 |
| `fod_collector_up` | `1` |
| `fod_telemetry_up{slot="client_a"}` | `0` — oczekiwane dla danych nieaktualnych |
| `python3 -m unittest discover -s tests -v` | 34/34 PASS |
| Stan repozytorium po teście | Bez zmian śledzonych |

## Dlaczego `telemetry_up = 0`?

Monitor zwrócił dwie sesje o **tej samej parze `host_name` + `mountpoint`** (dwa różne `session_id`). Ich `sample_age_seconds` wynosiło odpowiednio **589921** i **245926** sekund, przy skonfigurowanym limicie **30** sekund. `summary.stale_telemetry_sessions = 2`. Zatem nie było żadnej świeżej próbki; selektor nie pozwalał też odróżnić historycznych sesji. `summary.active_sessions = 2` nie jest dowodem świeżej telemetrii.

W badanym kontenerze `fod-stab09-lt-client` działał jedynie proces `sleep infinity`; nie było aktywnego montowania FOD. Nie dowodzi to braku klientów na wszystkich innych hostach. Wartość `heartbeat_age_seconds = 850834177` w obu sesjach jest nietypowa i wymaga osobnego sprawdzenia semantyki/źródła — nie wyciągano na jej podstawie wniosków o stanie lease.

**Nie zwiększaj** `max_sample_age_seconds` do wielu dni, nie usuwaj sesji z PostgreSQL i nie restartuj klientów tylko po to, aby uzyskać `telemetry_up = 1`. Ograniczony dostęp do tabel nie dowodzi automatycznie pełnej kwalifikacji bezpieczeństwa w innych instalacjach.

## Powtórzenie testu bez modyfikacji bazy

1. Zweryfikuj właściwy serwer i konto zgodnie z [instrukcją roli](monitor-role.pl.md). Ustaw `PGPASSFILE` i `FOD_MONITOR_DSN` w **tej samej powłoce**, z której uruchamiasz eksporter; nie wpisuj hasła do DSN.
2. Pobierz `fod-monitor cluster --json` i sprawdź strukturę oraz wiek próbek. Nie publikuj surowego JSON — może zawierać nazwy hostów i punkty montowania.
3. Przygotuj lokalny, nieśledzony `config.local.json` na podstawie `examples/exporter.example.json`. Użyj rzeczywistego `host_name` i opcjonalnie `mountpoint`; nie zakładaj, że historyczne sesje da się jednoznacznie rozróżnić.
4. Uruchom `python3 exporter.py --config config.local.json --once --verbose 1`. W tym scenariuszu oczekiwano `fod_collector_up 1` i `fod_telemetry_up{slot="client_a"} 0`.
5. Uruchom `python3 exporter.py --config config.local.json --port 9818 --verbose 1`, a w drugim terminalu `curl --fail http://127.0.0.1:9818/metrics`. Na końcu zatrzymaj własny proces eksportera.
6. Uruchom `python3 -m unittest discover -s tests -v`. Nie dodawaj lokalnego `config.local.json` ani zrzutów telemetrii do Git.

## Pozostałe bramki walidacyjne

- Działający klient FOD, świeże próbki, przejście `telemetry_up` do `1`, liczniki po zmianach oraz scenariusz duplikatów **świeżych** sesji.
- Integracja z rzeczywistym serwerem Prometheus, docelowa obsługa TLS/sekretów, narzut i izolacja błędów.
- Test aktualizacji istniejącej instalacji. Oddzielny kolektor PostgreSQL 18 ma własny zakres i nie jest objęty tą walidacją.

**Wniosek:** ścieżka odczytu i HTTP eksportera działa w przetestowanym scenariuszu nieaktualnych sesji. Nie potwierdzono pełnej pracy z aktywnym klientem ani gotowości produkcyjnej.
