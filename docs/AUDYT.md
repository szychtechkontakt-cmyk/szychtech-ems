# SzychTech EMS - raport z audytu (wersja 0.1.0)

Data audytu: 6 grudnia 2026. Zakres: cały projekt, czyli silnik, integracja z
Home Assistant, pulpit, testy, dokumentacja, pakiet HACS i licencja.

## Metoda

- Przegląd kodu pod kątem zgodności z Home Assistant 2026.x, obsługi wyjątków
  i bezpieczeństwa sterowania.
- Narzędzia: `ruff` (lint i format), `mypy` w trybie strict, `pytest` z
  `hypothesis` (testy własnościowe), `coverage`, `hassfest` i walidacja HACS.
- Testy integracyjne z prawdziwym rdzeniem Home Assistant 2026.10.4 w GitHub
  Actions na Linuksie (lokalnie na Windows się nie uruchamiają).
- Prawdziwa przeglądarka (Edge, cztery rozmiary ekranu) i testowy Home
  Assistant w GitHub Codespaces dla pulpitu i diagramu przepływów.

## Wyniki według obszarów

| Obszar | Wynik | Dowód i uwagi |
|---|---|---|
| Zgodność z Home Assistant 2026.x | zgodne | `probatio` zamiast `voluptuous`, `runtime_data`, `DataUpdateCoordinator`, brak przestarzałego `via_device`, minimalna wersja HA 2026.9.0 |
| Manifest i `hacs.json` | poprawne | `hassfest` i walidacja HACS w workflow `Validate`, klucze w wymaganej kolejności, brak zależności zewnętrznych |
| Config flow | poprawny | kreator i opcje dla symulacji i istniejących encji, walidacja pól, duplikaty, testy integracyjne |
| Koordynator | poprawny | jedno odświeżenie co 30 s, stan ograniczony przy problemach z danymi, plan i bramka przy każdej aktualizacji |
| Sensory i encje | poprawne | tłumaczenia pl i en kontrolowane testami, brak encji bez tłumaczenia stanów, atrybut `simulated` na wartościach wirtualnych |
| Typowanie | czyste | `mypy` strict dla silnika i testów, `mypy` integracji względem prawdziwego HA w CI |
| Obsługa wyjątków | poprawna | szerokie `except Exception` występują tylko w adapterach Modbus i MQTT i celowo zamieniają każdą awarię transportu na `AdapterError`; anulowanie zadania nie jest połykane |
| Testy jednostkowe | przechodzą | 509 testów (Windows i Linux, Python 3.13), pokrycie silnika około 97 % (pomiar sprzed dodania prognozy i stref taryfowych) |
| Testy integracyjne | przechodzą | 101 testów z prawdziwym Home Assistant 2026.10.4 w CI, w tym tryby sterowania, zatrzymanie, przywracanie po restarcie i wyładowanie integracji |
| Bezpieczeństwo sterowania | spełnione w zakresie wersji | patrz niżej |
| Dokumentacja | kompletna | instalacja, konfiguracja, sterowanie, przykłady, architektura, lista zmian, polityka bezpieczeństwa, zasady współpracy; przykładowy kod z dokumentacji jest wykonywany w testach, a odnośniki sprawdzane |
| Instalacja przez HACS | gotowa do sprawdzenia | repozytorium publiczne, `hacs.json`, tematy repozytorium, ikony marki w `brand/`; instalacja z prawdziwego HACS nie była jeszcze wykonana |
| Licencja | poprawna | Apache-2.0, pełny tekst w `LICENSE`, zgodnie z `pyproject.toml` |

## Aktualizacja: ceny rynkowe RCE i układ pulpitu

Po pierwszej wersji audytu doszły dwie zmiany, sprawdzone tak samo (testy,
CI, prawdziwa przeglądarka):

- **Ceny RCE z PSE i strategia „Ceny rynkowe (RCE)”.** Czysty silnik
  (`engine/prices.py`, `engine/market.py`) z testami własnościowymi, klient
  pobierania (`rce.py`) i testy integracyjne z udawanym serwerem PSE. Pobieranie
  jest opcjonalne i domyślnie wyłączone, bo to jedyna funkcja łącząca się z
  internetem. Zabezpieczenia klienta: limit czasu i rozmiaru, podążanie tylko
  za adresem PSE, ponawianie po 5 minutach, przerwa co najmniej 30 minut między
  pobraniami, a awaria nie zakłóca reszty EMS. Strategia bez cen działa jak
  autokonsumpcja i mówi o tym w uzasadnieniu. Format odpowiedzi PSE sprawdziłem
  na żywym API 6 grudnia 2026 (kwadranse, zł za MWh, czas wiersza to koniec
  kwadransa, 100 wierszy na stronę), a działanie w Home Assistant na instancji
  testowej z prawdziwymi cenami (status OK, ceny i rekomendacja).
- **Układ pulpitu.** Pomiar w prawdziwej przeglądarce (Edge) pokazał, że na
  laptopie 1229×600 diagram kończył się na 749 px, czyli poza oknem.
  Pierwsza poprawka liczona w kolumnach siatki okazała się krucha, bo liczba
  kolumn widoku zależy od szerokości (mój błąd, wykryty kolejnym pomiarem).
  Obecne rozwiązanie dobiera wysokość pola diagramu do wysokości okna (cztery
  klasy), a obraz skaluje się do pola. Zmierzone dolne krawędzie diagramu:
  553 px (okno 600), 617 px (650), 681 px (730), 745 px (940). Testy pilnują, że
  klasy pokrywają każdy rozmiar okna dokładnie raz i że pole mieści się w
  najmniejszym oknie swojej klasy.

Znane ograniczenia tej części:

- Model RCE jest uproszczony: nie zna warunków rozliczeń prosumenta (na przykład
  zasad depozytu) ani prognozy produkcji PV. Zalecenia sprzedaży z magazynu i
  ładowania z sieci to propozycje do sprawdzenia na własnych rachunkach.
- Testy CI używają udawanego PSE. Zgodność z prawdziwym API sprawdziłem ręcznie
  jednorazowo, więc zmiana formatu po stronie PSE wymagałaby poprawki.
- Wysokości klas okna wynikają z pomiaru w Edge. Inne przeglądarki i nietypowe
  paski narzędzi mogą się nieco różnić, a okna niższe niż 600 px nie są
  obsługiwane.

## Bezpieczeństwo sterowania

Sprawdzone testami (jednostkowymi i integracyjnymi):

- rzeczywistego sterowania nie da się wybrać ani uzbroić (nie ma adaptera
  sprzętu), a start Home Assistant zawsze zaczyna od monitorowania,
- tryb monitorowania i rekomendacji niczego nie wysyła, sterowanie symulowane
  trafia tylko do urządzenia wirtualnego,
- walidator odrzuca lub zmniejsza komendy względem limitów baterii, falownika
  i przyłącza oraz przy braku aktualnych danych,
- ręczne zatrzymanie blokuje komendy, oddaje urządzenia i przetrwa restart,
- po trzech nieudanych wysyłkach bramka wstrzymuje komendy i oddaje urządzenia,
- niezmienione komendy nie są powtarzane, a zwiększanie mocy jest ograniczone
  w czasie,
- przy wyładowaniu integracji urządzenia są oddawane ich własnej logice,
- komendy MQTT nigdy nie są publikowane z flagą *retain*.

System nie zastępuje zabezpieczeń sprzętowych ani BMS i tak jest opisany w
dokumentacji.

## Lista napraw wykonanych w audycie i przy kolejnych sprawdzeniach

1. **Luka po restarcie.** Przywrócony tryb mógł zostać przetworzony przed
   przywróceniem przełącznika zatrzymania, więc zatrzymany EMS mógł wysłać jedną
   komendę. Teraz encje tylko przywracają stan, a pierwsze przetworzenie komend
   następuje po przywróceniu wszystkich. Dodany test.
2. **Opóźnione zatrzymanie.** Odświeżenie przez `async_request_refresh` jest w
   Home Assistant odbijane (debounce), więc przełącznik zatrzymania mógł
   reagować z opóźnieniem. Tryb sterowania i zatrzymanie używają teraz
   bezpośredniego `async_refresh`.
3. **Śledzenie urządzeń po nazwie.** Bramka mogła nie oddać urządzenia, gdy dwa
   adaptery miały tę samą nazwę. Teraz identyfikuje je po obiekcie.
4. **Brak oddawania przy wyładowaniu.** Dodano `async_shutdown` wywoływane przy
   wyładowaniu integracji.
5. **Diagnostyka** nie zawierała stanu sterowania. Dodano sekcję `control`.
6. **Ikony marki** nie istniały, a walidacja HACS miała wyłączone sprawdzanie.
   Dodano folder `brand/` (obsługiwany od Home Assistant 2026.3) i usunięto
   wyłączenie.
7. **Brak dokumentów** (lista zmian, polityka bezpieczeństwa, zasady współpracy,
   instrukcje). Dodane, a dokumentacja jest sprawdzana testami. Włączone też
   prywatne zgłaszanie podatności w repozytorium.
8. **Środowisko testów.** Ścieżka testów jednostkowych była ustawiona tak, że
   moduł `select.py` integracji przesłaniał bibliotekę standardową. Naprawione
   w `tests/unit/conftest.py`.
9. **Niestabilne testy własnościowe.** Limit czasu `hypothesis` wyłączony,
   bo na obciążonej maszynie dawał fałszywe błędy.
10. **Pulpit i diagram** (przegląd w prawdziwej przeglądarce): diagram na całą
    szerokość sekcji, czytelne nazwy kafli, ciemne pola formularzy, wykresy w
    pełnej szerokości z czytelną legendą, osobny pionowy diagram na telefon.
11. **Wcześniejsze znaleziska** (testy własnościowe i testy w CI): rozładowanie
    baterii mogło przekroczyć limit oddawania do sieci, więc walidacja
    najpierw zmniejsza rozładowanie; nieprawidłowe oczekiwania w testach stref
    czasowych.

## Czego nie sprawdzono i ograniczenia

- **Prawdziwa instalacja.** Projekt był sprawdzany na symulacji i na
  czujnikach testowych, nie na prawdziwym falowniku, liczniku i baterii z
  czujnikami z Home Assistant. Zachowanie z danymi z prawdziwych urządzeń
  (opóźnienia, skoki, nietypowe jednostki) może ujawnić nowe przypadki.
- **Prawdziwy sprzęt.** Nie istnieje adapter sprzętu ani profile urządzeń.
  Szkielety Modbus i MQTT były testowane tylko na udawanych transportach.
- **Instalacja z HACS.** Nie wykonano jej na prawdziwym HACS. Walidacja
  automatyczna przechodzi, ale pierwsza instalacja z HACS wymaga potwierdzenia.
- **Test długotrwały.** Nie wykonano wielodniowego testu stabilności.
- **Prognozy.** Prognoza PV pochodzi z czujników użytkownika (np. Forecast.Solar) albo z uproszczonego modelu w symulacji, a jej jakość nie była sprawdzana na prawdziwych danych. Ceny
  rynkowe są używane tylko po włączeniu RCE.
- **Ocena jakości HA.** Nie przeprowadzono formalnej oceny wg skali jakości
  Home Assistant (`quality_scale`).
- **Wydanie.** Wydanie 0.1.0 jest publikowane jako wersja wstępna (pre-release)
  w GitHub. Wersja w manifeście to 0.1.0.
- **Nowe funkcje bez próby na prawdziwej instalacji.** Prognoza PV, strefy
  taryfowe (G12, G12w), koszt zużycia baterii, ładowanie samochodu według
  ceny, alerty z dziennikiem w Logbooku oraz liczniki energii dla panelu
  Energia mają testy jednostkowe i integracyjne, ale nie były sprawdzane na
  prawdziwych czujnikach. Plan próby opisuje `docs/PILOT.md`.
- **Testy integracyjne lokalnie.** Działają tylko na Linuksie lub w WSL.

## Ocena gotowości do publikacji

**Wersja 0.1.0 nadaje się do publikacji jako wersja wstępna (beta) w
repozytorium niestandardowym HACS**, w trybach monitorowania, rekomendacji i
sterowania na symulacji. Ostatni przebieg CI (commit `f4f1cca`) jest zielony:
testy jednostkowe na Windows i Linuksie, testy integracyjne z Home Assistant
2026.10.4, `hassfest` i walidacja HACS bez wyłączonego sprawdzania ikon marki.

**Nie jest gotowa do rzeczywistego sterowania i nie powinna być opisywana jako
stabilna.** Przed oznaczeniem jej jako stabilnej potrzeba co najmniej:
sprawdzenia na prawdziwej instalacji z prawdziwymi czujnikami, instalacji z
prawdziwego HACS, dłuższego testu działania oraz (dla sterowania) adaptera
sprzętu z profilami sprawdzonymi na prawdziwych urządzeniach.

## Zalecane kolejne kroki

1. Zainstalować przez HACS na instancji testowej i dodać prawdziwe czujniki.
2. Obserwować rekomendacje przez kilka dni w trybie monitorowania i porównać z
   rzeczywistością.
3. Utworzyć wydanie 0.1.0 w GitHub z opisem z listy zmian.
4. Dopiero potem planować adapter sprzętu, zaczynając od odczytów bez zapisów.
