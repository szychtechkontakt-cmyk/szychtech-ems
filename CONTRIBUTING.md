# Współpraca przy projekcie

Dziękujemy za zainteresowanie. Zgłoszenia błędów i propozycje są mile widziane.

## Zasady, których pilnuje projekt

- Silnik (`custom_components/szychtech_ems/engine`) to **czysty Python bez
  importów Home Assistant** i bez zależności zewnętrznych. Test
  `test_engine_boundary` to wymusza.
- Podział na optymalizator, walidator bezpieczeństwa, bramkę komend i adapter
  jest wiążący. Żaden element nie może wysyłać komend z pominięciem bramki.
- Rzeczywiste sterowanie musi pozostać wyłączone i niemożliwe do włączenia
  przypadkowo. Zmiany w tym obszarze wymagają testów, także przypadków awarii.
- Żadnych zewnętrznych modeli AI ani usług chmurowych w optymalizacji.
- Nie dodajemy profili prawdziwych urządzeń bez dokumentacji producenta i
  sprawdzenia na tym urządzeniu.

## Środowisko i testy

Szczegóły w [README.md](README.md). W skrócie:

```bash
pip install -r requirements_test.txt
python -m pytest
ruff check .
ruff format --check .
MYPYPATH=custom_components/szychtech_ems mypy -p engine
MYPYPATH=custom_components/szychtech_ems mypy tests/unit
```

Testy integracyjne z Home Assistant uruchamiają się w GitHub Actions na Linuksie
(lokalnie: Linux lub WSL, `requirements_test_ha.txt`).

## Zgłoszenie zmiany

1. Utwórz gałąź i wprowadź zmianę razem z testami.
2. Upewnij się, że przechodzą ruff, mypy i testy.
3. Opisz w zgłoszeniu zmiany, powód i sposób sprawdzenia. Zmiany widoczne dla
   użytkownika dopisz do [CHANGELOG.md](CHANGELOG.md).

Teksty dla użytkownika powstają po polsku i po angielsku (`strings.json`,
`translations/`). Licencja wkładu: Apache-2.0, jak całego projektu.
