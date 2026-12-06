# SzychTech EMS - architektura i założenia wiążące

Dokument zatwierdzony przed rozpoczęciem implementacji. Każda zmiana tych
założeń wymaga świadomej decyzji autora projektu.

## Założenia wiążące

1. **Czysty Python w `engine/`.** Silnik nie importuje Home Assistant ani
   żadnych bibliotek spoza standardowej biblioteki Pythona. Importy wewnętrzne
   są względne i nie wychodzą poza `engine`. Pilnuje tego test
   `tests/unit/test_engine_boundary.py`.
2. **Rozdzielenie odpowiedzialności.** Optymalizator wyłącznie proponuje plan.
   `SafetyValidator` jest niezależnym modułem, który może przyciąć lub
   odrzucić każdą akcję. Executor wykonuje tylko akcje zatwierdzone przez
   walidator.
3. **`EnergySnapshot` to wspólny model danych** dla symulatora i dla
   rzeczywistych źródeł z encji Home Assistant. Strategie, optymalizator
   i walidator nie wiedzą, skąd pochodzą dane.
4. **Fizyka kroku czasowego.** Silnik uwzględnia długość kroku czasowego,
   sprawność ładowania i rozładowania, limity mocy, pojemność baterii oraz
   granice SOC. Energia jest liczona z mocy i czasu kroku, a nie przyjmowana
   jako stała.
5. **Determinizm.** Bieżący czas jest zawsze przekazywany do silnika z
   zewnątrz. Silnik nie czyta zegara systemowego ani nie losuje.
6. **Interfejs użytkownika.** Bez własnego frontendu. Integracja dostarcza
   sensory oraz przykładowy dashboard YAML zbudowany z natywnych kart HA.
   Podstawowe działanie nie zależy od zewnętrznych kart.
7. **Modbus i MQTT** na tym etapie istnieją tylko jako interfejsy i szkielety.
   Nie wysyłają żadnych komend do urządzeń.
8. **Optymalizacja lokalna.** Wszystkie obliczenia działają lokalnie, bez
   usług chmurowych i bez zewnętrznych modeli AI.
9. **Rzeczywiste sterowanie jest wyłączone.** Nie da się go włączyć
   przypadkowo. Po restarcie Home Assistant system zawsze startuje w trybie
   monitorowania. Integracja nie zastępuje zabezpieczeń sprzętowych ani BMS.

## Warstwy

```
Adaptery źródeł (encje HA, symulator, później Modbus/MQTT)
  -> normalizacja i walidacja (jednostki, wiek danych, unknown/unavailable)
  -> EnergySnapshot
  -> silnik: symulator, strategie, optymalizator -> Plan z uzasadnieniem
  -> SafetyValidator (prawo veta: limity baterii, falownika, przyłącza, dane)
  -> CommandGate (tryb, uzbrojenie, zatrzymanie, awarie, powtórzenia)
  -> adapter urządzenia (symulowany; Modbus i MQTT jako szkielety)
  -> encje Home Assistant
```

Bramka komend (`engine/control.py`) i adaptery (`engine/adapters/`) są częścią
czystego silnika. Transport (klient Modbus, klient MQTT) jest wstrzykiwany
przez integrację. Zasady bezpieczeństwa opisuje [STEROWANIE.md](STEROWANIE.md).

## Model danych i jednostki (etap 3)

Jednostki wewnętrzne: moc w W, energia w Wh, SOC w %, cena w walucie za
kWh. Jednostki z Home Assistant są rozpoznawane dokładnie, z rozróżnieniem
wielkości liter ("mW" to miliwat, "MW" to megawat). Nieznana jednostka jest
błędem, nigdy wartością domyślną.

Konwencje znaków: `GRID_POWER` dodatni to pobór z sieci, ujemny to eksport.
`BATTERY_POWER` dodatni to ładowanie, ujemny to rozładowanie. Produkcja PV,
zużycie domu i moc ładowarki EV nigdy nie są ujemne. Bilans chwilowy bez
strat: `pv + grid == load + ev + battery`.

Każdy odczyt w `EnergySnapshot` ma źródło, znacznik czasu i flagę symulacji.
Silnik korzysta z wartości tylko przez `fresh_value`, które zwraca `None`
dla odczytu brakującego lub zbyt starego. Na takiej podstawie nie powstanie
żadna komenda.

## Testy

- `tests/unit` - silnik i pliki repozytorium, bez Home Assistant, działają
  lokalnie na Windows i Linux.
- `tests/integration` - testy z prawdziwym rdzeniem Home Assistant
  (`pytest-homeassistant-custom-component`), uruchamiane w GitHub Actions
  na Linuksie.
- `hassfest` i walidacja HACS w workflow `Validate`.

## Plan etapów

| Etap | Zakres | Status |
|---|---|---|
| 1 | Szkielet repozytorium, manifest, hacs.json, CI, pusty silnik | zakończony |
| 2 | Setup, unload, config flow, koordynator, sensory diagnostyczne | zakończony |
| 3 | `engine/models` i `engine/units` (EnergySnapshot) | zakończony |
| 4 | Symulator i sensory symulacji | zakończony |
| 5 | Strategie, optymalizator, SafetyValidator | zakończony |
| 6 | Adapter encji HA, options flow, reconfigure | zakończony |
| 7 | Sensory i pulpit przepływów energii (diagram Sankey, motyw) | zakończony |
| 8 | Bezpieczeństwo i przyszłe sterowanie: bramka komend, tryby, szkielety Modbus i MQTT (bez wysyłki do sprzętu) | zakończony |
| 9 | Audyt, dokumentacja, ikony marki, wydanie 0.1.0 | patrz [AUDYT.md](AUDYT.md) |

Numeracja etapów powyżej jest wewnętrzna. W planie ośmiu poleceń etap 8 tej
tabeli to polecenie 7 (bezpieczeństwo), a etap 9 to polecenie 8 (audyt).

## Ikony marki

Ikony i logo leżą w `custom_components/szychtech_ems/brand/` (`icon.png`,
`icon@2x.png`, `logo.png`, `logo@2x.png`). Od Home Assistant 2026.3
integracje niestandardowe mogą dostarczać własne grafiki marki w folderze
`brand/`, bez dodatkowych ustawień w manifeście i bez wpisu w repozytorium
`home-assistant/brands`. Nasza minimalna wersja HA (2026.9.0) to obsługuje.

## Minimalna wersja Home Assistant

**2026.9.0.** Od tej wersji HA używa biblioteki `probatio` zamiast
`voluptuous` (nowy kod nie może importować `voluptuous`). Integracja
korzysta z `probatio`, więc starsze wersje HA nie są obsługiwane.
