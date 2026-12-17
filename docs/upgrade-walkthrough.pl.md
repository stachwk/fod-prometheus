# Aktualizacja fod-prometheus krok po kroku

[Instalacja](first-install.pl.md) · [Konfiguracja](configuration.md) · [English](upgrade-walkthrough.md)

**Zakres:** aktualizacja niezależnego eksportera sesji FOD i/lub opcjonalnego kolektora PostgreSQL 18. **Nie** aktualizuje FOD, schematu bazy ani PostgreSQL. To prototyp, a cała procedura upgrade nie została jeszcze przetestowana end-to-end na czystej instalacji. Wymagania FOD opisuje [osobny przewodnik](https://github.com/stachwk/fod-doc/blob/main/docs/upgrade-walkthrough.pl.md).

## 1. Sprawdź stan przed zmianą

Na hoście eksportera:

```bash
cd ~/git/fod-prometheus || exit 1
git status --short --branch
git log -1 --oneline
python3 --version
python3 -m unittest discover -s tests -q
```

**Oczekiwany wynik:** czyste repozytorium i zaliczone testy. Jeśli są lokalne zmiany, **STOP**: najpierw je przejrzyj, nie nadpisuj. Zapisz aktualny commit, konfigurację procesu/usługi, adresy celów Prometheus, wersję `fod-monitor` i PostgreSQL oraz sposób uruchamiania. Sprawdź, czy obydwa eksportery są używane, czy tylko jeden.

## 2. Zabezpiecz konfigurację i przygotuj rollback

Zapisz w bezpiecznym miejscu kopie `config.local.json`, `pg-exporter.local.json` (jeśli istnieją), ustawień systemd/supervisora i chronionych plików libpq. Nie zapisuj sekretów w Git ani w logach. Zapisz poprzedni commit:

```bash
git rev-parse HEAD
git status --porcelain
```

Upewnij się, że możesz wrócić do poprzedniego commita i odtworzyć starą konfigurację **bez cofania FOD ani bazy**. Sprawdź, czy nowy eksporter obsługuje istniejące nazwy metryk, etykiety, jednostki i schemat odpowiedzi `fod-monitor`. Jeśli nie — **STOP** i przygotuj osobną migrację dashboardów/reguł.

## 3. Zatrzymaj eksportery, nie bazę

Zatrzymaj uruchomione procesy w kontrolowany sposób (Ctrl+C w terminalu albo odpowiednią usługą systemd/supervisora). Nie zatrzymuj PostgreSQL i nie odmontowuj FOD. Nie uruchamiaj dwóch instancji na tym samym porcie.

```bash
ss -ltn '( sport = :9818 or sport = :9819 )'
```

**Oczekiwany wynik:** brak aktywnego nasłuchu poprzednich procesów na portach 9818 i 9819. Jeżeli nasłuch nadal działa, **STOP** — ustal właściciela procesu przed dalszymi zmianami.

## 4. Pobierz zatwierdzoną wersję

Przy czystym drzewie na właściwej gałęzi:

```bash
cd ~/git/fod-prometheus || exit 1
git fetch origin
git diff --stat HEAD..origin/main
git log --oneline HEAD..origin/main
```

**Przejrzyj zmiany przed wdrożeniem.** Jeżeli aktualizujesz do zatwierdzonego `main` i obecna gałąź to `main`, wykonaj:

```bash
git pull --ff-only origin main
```

Nie wykonuj `git reset --hard`, `git clean -fd` ani automatycznego merge, gdy są lokalne modyfikacje. W instalacji opartej na tagu/commicie zastosuj zamiast tego wcześniej zatwierdzony ref.

## 5. Sprawdź konfigurację i regresję

```bash
python3 -m unittest discover -s tests -q
test ! -f config.local.json || python3 -m json.tool config.local.json >/dev/null
test ! -f pg-exporter.local.json || python3 -m json.tool pg-exporter.local.json >/dev/null
git status --short --branch
```

**Oczekiwany wynik:** testy PASS, poprawny JSON i brak nieoczekiwanych zmian. Sprawdź zakresy `interval_seconds`, `timeout_seconds`, `slots` oraz połączenie libpq według [konfiguracji](configuration.md). Nie zmieniaj przy okazji częstotliwości odpytywania PostgreSQL ani parametrów FOD.

## 6. Uruchom test jednorazowy i proces ciągły

Dla eksportera sesji FOD, **jeśli jest skonfigurowany**:

```bash
python3 exporter.py --config config.local.json --once --verbose 1
```

Dla kolektora PostgreSQL 18, **jeśli jest skonfigurowany**:

```bash
python3 pg_exporter.py --config pg-exporter.local.json --once --verbose 1
```

**Oczekiwany wynik:** poprawne metryki `fod_collector_up 1` i/lub `fod_pg_collector_up 1`. Pierwsza próbka ustanawia bazę, więc liczniki przyrostowe mogą wynosić zero. Jeżeli połączenie lub uprawnienia nie działają, **nie przechodź dalej**.

Uruchom eksportery ponownie **dotychczasową metodą zarządzania procesami**, a następnie sprawdź z tego samego hosta:

```bash
curl --fail http://127.0.0.1:9818/metrics
curl --fail http://127.0.0.1:9819/metrics
```

Uruchamiaj tylko polecenia dla rzeczywiście aktywnych eksporterów. **Oczekiwany wynik:** odpowiedź HTTP, prawidłowy stan kolektora i właściwe serie; sprawdź też cele Prometheus, dashboardy i reguły alertów. Porty pozostają tylko na loopback.

## 7. Rollback i kryterium zakończenia

Jeśli regresja lub semantyka metryk nie przechodzi: zatrzymaj nowy proces, przywróć **poprzedni zapisany commit** i chronioną konfigurację, uruchom testy oraz proces dotychczasową metodą. Nie cofaj FOD/PostgreSQL jako elementu rollback eksportera. Nie usuwaj lokalnych plików ani sekretów; użyj osobnego checkoutu lub bezpiecznego przełączenia zatwierdzonego refa.

**PASS** dopiero po zaliczeniu testów, jednorazowego odczytu, ciągłego scrape, weryfikacji etykiet/liczników, alertów i braku nieoczekiwanych zmian. Produkcyjny TLS, uprawnienia i długotrwałe działanie pozostają osobnymi wymaganiami kwalifikacyjnymi.
