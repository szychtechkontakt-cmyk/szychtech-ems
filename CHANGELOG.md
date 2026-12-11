# Lista zmian

Format wzorowany na [Keep a Changelog](https://keepachangelog.com/pl/1.1.0/),
wersjonowanie zgodne z [SemVer](https://semver.org/lang/pl/).

## [Niewydane]

## [0.1.2] - 2026-12-11

### Dodane

- Kontrola instalacji dla prawdziwych czujników: wykrywa odwrócony znak mocy
  sieci i baterii (z bilansu mocy), stan naładowania sprzeczny z mocą baterii,
  zawieszone, nieaktualne i nierealne czujniki oraz brakujące czujniki. Czujnik
  z wynikiem, sekcja na pulpicie, wpis w diagnostyce i alert, gdy poważny
  problem trwa ponad godzinę.
- Plan na najbliższe 24 godziny: wykres naładowania magazynu, mocy i cen.
- Porównanie kosztu wszystkich strategii na tych samych godzinach.
- Najlepsze godziny startu bojlera, pralki, zmywarki i pompy ciepła.
- Prognoza zużycia domu z historii Home Assistant. Strategie kosztowe kupują
  prąd tylko, gdy magazyn nie ma jeszcze tyle, ile zabraknie w drogich
  godzinach.

## [0.1.1] - 2026-12-07

### Zmienione

- Strategie kosztowe nie kupują prądu w tanich godzinach, gdy słońce daje już
  nadwyżkę, a prognoza na resztę dnia wystarczy na napełnienie magazynu.

- Przy taryfie strefowej progi "tania" i "droga" biorą się z cen stref.
  Wcześniej domyślny próg "droga" był wyższy niż cena drogiej strefy i magazyn
  w strategii kosztowej nigdy się nie rozładowywał.

### Naprawione

- Po restarcie dziennik i alerty nie zawierają już rekomendacji policzonej z
  domyślnych ustawień, zanim wróciły zapisane.

### Dodane

- Opisy działania strategii na pulpicie.
- Informacja przy rezerwie baterii, czy jest teraz wymuszana, a jeśli nie, to
  dlaczego.

## [0.1.0] - 2026-12-06

Pierwsze wydanie. Tryb monitorowania, rekomendacji i sterowania na symulacji.
**Nic nie jest wysyłane do prawdziwych urządzeń.**

### Dodane

- Integracja Home Assistant z konfiguracją w interfejsie (kreator, opcje),
  koordynatorem danych, diagnostyką i usługą eksportu pulpitu.
- Silnik w czystym Pythonie bez importów Home Assistant: wspólny model
  `EnergySnapshot`, jednostki, symulator z krokiem czasowym, sprawnościami i
  limitami, strategie i optymalizator z uzasadnieniami po polsku i angielsku.
- Źródła danych: symulacja oraz istniejące encje Home Assistant (z
  odwracaniem znaków i kontrolą świeżości danych).
- Niezależny walidator bezpieczeństwa: limity baterii, stanu naładowania,
  falownika i przyłącza oraz brak aktualnych danych.
- Bramka komend: tryby pracy, uzbrajanie, ręczne zatrzymanie, wstrzymanie po
  awarii komunikacji, ochrona przed powtarzaniem komend, bezpieczny stan po
  restarcie.
- Szkielety adapterów Modbus TCP/RTU i MQTT oraz adapter symulowany (bez
  profili prawdziwych urządzeń).
- Pulpit przepływów energii z diagramem w stylu Sankey (wersja szeroka i na
  telefon), motyw SzychTech, tłumaczenia pl i en. Na laptopie cały diagram
  mieści się w oknie bez przewijania (wysokość dobierana do wysokości okna,
  sprawdzona w prawdziwej przeglądarce).
- Ceny rynkowe RCE z PSE (opcjonalne, domyślnie wyłączone) i strategia
  **Ceny rynkowe (RCE)**: zalecenia sprzedaży, magazynowania i kupna według
  cen, z modelem ceny zakupu (stała albo RCE plus narzut), mnożnikiem ceny
  sprzedaży i minimalną różnicą cen. Koszty w symulacji liczone według RCE.
  Manifest: `iot_class` zmieniony na `cloud_polling`.
- Prognoza produkcji PV (z czujników prognozy albo z modelu w symulacji):
  strategia rynkowa nie kupuje energii, którą słońce da za darmo.
- Taryfy strefowe (jak G12 i G12w) z godzinami taniej strefy, koszt zużycia
  baterii dodawany do minimalnej różnicy cen, zalecenie wstrzymania ładowania
  samochodu, gdy energia jest droga (opcja, domyślnie wyłączona).
- Alerty (szczyt cen jutro, awaria cen RCE, czujniki bez danych) jako zdarzenia i
  opcjonalne powiadomienia oraz dziennik rekomendacji w Logbooku.
- Czujniki energii liczone z czujników mocy dla panelu Energia (tryb istniejących
  encji).
- Instrukcja próby na własnej instalacji (`docs/PILOT.md`).
- Ikony marki, dokumentacja (instalacja, konfiguracja, sterowanie, przykłady,
  raport z audytu).

### Znane ograniczenia

- Brak rzeczywistego sterowania i adaptera sprzętu (świadomie).
- Brak sprawdzenia na prawdziwej instalacji z prawdziwymi czujnikami.
- Prognoza PV jest prostym przybliżeniem (energia do końca dnia i jutro), nie
  godzinową krzywą.
- Strategia RCE jest uproszczona: nie zna warunków rozliczeń prosumenta i
  traktuje zalecenia jako propozycje do sprawdzenia na własnych rachunkach.
