# SzychTech EMS - instrukcja instalacji

SzychTech EMS to integracja do Home Assistant. W tej wersji (0.1.0) pracuje
w trybie monitorowania, rekomendacji i sterowania na symulacji. Nie wysyła
żadnych komend do prawdziwych urządzeń. Szczegóły: [STEROWANIE.md](STEROWANIE.md).

## Wymagania

- Home Assistant w wersji **2026.9.0 lub nowszej**. Od tej wersji HA używa
  biblioteki `probatio` zamiast `voluptuous`, a integracja z niej korzysta.
- Dostęp do dodawania integracji niestandardowych (HACS albo kopiowanie plików).
- Żadnych dodatkowych bibliotek: integracja nie ma zależności zewnętrznych.

Zalecenie: na początek zainstaluj ją na instancji testowej, a nie na domowej
instalacji, z której korzystasz na co dzień. To wersja początkowa.

## Instalacja przez HACS (zalecana)

1. W Home Assistant otwórz **HACS**, następnie menu z trzema kropkami i
   **Repozytoria niestandardowe**.
2. Wklej adres `https://github.com/szychtechkontakt-cmyk/szychtech-ems` i wybierz
   kategorię **Integracja**.
3. Znajdź na liście **SzychTech EMS**, kliknij **Pobierz** i wybierz wersję.
4. **Uruchom ponownie Home Assistant** (Ustawienia, System, Uruchom ponownie).
5. Dodaj integrację: **Ustawienia, Urządzenia i usługi, Dodaj integrację**,
   wyszukaj **SzychTech EMS**. Dalszy ciąg w [KONFIGURACJA.md](KONFIGURACJA.md).

## Instalacja ręczna

1. Pobierz repozytorium (przycisk **Code**, **Download ZIP**) albo sklonuj je:
   `git clone https://github.com/szychtechkontakt-cmyk/szychtech-ems`.
2. Skopiuj folder `custom_components/szychtech_ems` do katalogu
   `<katalog konfiguracji HA>/custom_components/`. Powstać ma ścieżka
   `<katalog konfiguracji HA>/custom_components/szychtech_ems/manifest.json`.
3. Uruchom ponownie Home Assistant i dodaj integrację jak wyżej.

## Motyw SzychTech i pulpit przepływów energii (opcjonalnie)

Motyw nadaje pulpitowi wygląd zgodny ze stroną szychtech.pl. Bez motywu pulpit
działa, ale ma Twój domyślny wygląd.

1. Skopiuj `themes/szychtech_ems.yaml` do `<katalog konfiguracji HA>/themes/`.
2. W `configuration.yaml` dodaj:

   ```yaml
   frontend:
     themes: !include_dir_merge_named themes
   ```

3. Uruchom ponownie HA albo wywołaj usługę **Frontend: Załaduj motywy**.

Pulpit generuje się dla Twojej instalacji, bo identyfikatory encji zależą od
języka HA i nazwy instalacji:

1. **Narzędzia deweloperskie, Akcje**, wybierz **SzychTech EMS: Export dashboard**
   i uruchom ją. Przy kilku instalacjach wskaż właściwą.
2. Skopiuj wartość `yaml` z odpowiedzi.
3. **Ustawienia, Pulpity, Dodaj pulpit**, otwórz go, w menu z trzema kropkami
   wybierz **Edytuj pulpit**, potem **Surowy edytor konfiguracji**, wklej i zapisz.

Przykład gotowego pulpitu: [dashboard_example.yaml](dashboard_example.yaml).

## Aktualizacja

- HACS: **Aktualizuj** przy SzychTech EMS, potem restart Home Assistant.
- Ręcznie: podmień folder `szychtech_ems` i uruchom HA ponownie.

Po aktualizacji wyeksportuj pulpit jeszcze raz, jeśli w wydaniu doszły nowe
encje (lista zmian w [CHANGELOG.md](../CHANGELOG.md)).

## Odinstalowanie

1. **Ustawienia, Urządzenia i usługi, SzychTech EMS**, trzy kropki, **Usuń**.
2. HACS: **Usuń** przy SzychTech EMS. Ręcznie: usuń folder `szychtech_ems`.
3. Uruchom ponownie HA. Usuń też zbudowany pulpit i plik motywu, jeśli ich
   dodałeś.

Integracja nie zmienia ustawień żadnych urządzeń, więc po jej usunięciu nic
nie trzeba przywracać.

## Zgłaszanie problemów

W zgłoszeniu na GitHubie podaj wersję HA, wersję integracji i plik
diagnostyczny (**Ustawienia, Urządzenia i usługi, SzychTech EMS, trzy kropki,
Pobierz diagnostykę**). Plik zawiera stan sterowania i ostatnie decyzje, ale
żadnych haseł ani adresów prywatnych.
