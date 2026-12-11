# SzychTech EMS - próba na własnej instalacji

Ta próba jest ostatnim krokiem przed uznaniem wersji za stabilną i **może ją
przeprowadzić tylko właściciel prawdziwej instalacji**: wymaga prawdziwych
czujników i kilku dni obserwacji. Ten dokument mówi, jak ją zrobić bezpiecznie
i czego szukać. EMS w tej wersji niczego nie wysyła do urządzeń, więc próba
niczym nie grozi instalacji. Jedynym ryzykiem jest to, że rekomendacje okażą
się nietrafne, i właśnie to chcesz sprawdzić.

## Przed startem

1. Zainstaluj integrację na instancji testowej albo na domowej, według
   [INSTALACJA.md](INSTALACJA.md). Nie trzeba niczego wyłączać: EMS tylko czyta.
2. Dodaj integrację ze źródłem **Istniejące encje** i wskaż prawdziwe czujniki
   ([KONFIGURACJA.md](KONFIGURACJA.md), punkt 2b). Zwróć uwagę na znaki:
   moc sieci (dodatnia przy poborze) i moc baterii (dodatnia przy ładowaniu).
3. Wpisz prawdziwe parametry baterii i limity przyłącza.
4. Zostaw **Tryb sterowania: Tylko monitorowanie** albo wybierz *Rekomendacje*.
5. Opcjonalnie wskaż czujniki prognozy PV (Forecast.Solar, Solcast) i włącz
   ceny RCE z wybraną strategią.

## Dzień pierwszy: czy dane są poprawne

Najpierw spójrz na czujnik **Kontrola instalacji** i sekcję o tej samej
nazwie na pulpicie. EMS sam obserwuje odczyty i po kilkunastu minutach mówi,
co wygląda źle:

| Wynik | Znaczenie |
|---|---|
| Zbieranie danych | za mało pomiarów, poczekaj (najlepiej kilka godzin w dzień z produkcją PV) |
| OK | bilans mocy się zgadza, nic nie wygląda na zawieszone |
| Sprawdź czujniki | ostrzeżenie, na przykład bilans się nie zgadza albo czujnik stoi |
| Nie ufaj rekomendacjom | prawdopodobny błąd znaku albo jednostki, EMS podaje, co zmienić |

Najczęstsze znaleziska i co z nimi zrobić:

- **Odwrócony znak sieci albo baterii.** Zmień w ustawieniach integracji
  odpowiednią opcję na przeciwną (EMS napisze którą). Po zmianie ustawień
  integracja przeładowuje się i kontrola zaczyna od zera, więc odczekaj
  kilkanaście minut na nowy wynik.
- **Stan naładowania przeciwny do mocy baterii.** Zły znak mocy baterii albo
  zły czujnik stanu naładowania.
- **Bilans się nie zgadza, a zamiana znaków nie pomaga.** Zwykle czujnik mocy
  domu nie obejmuje ładowarki auta, falownika albo pompy ciepła, albo jeden
  czujnik jest w złej jednostce.
- **Czujnik zawieszony albo nieaktualny.** Sprawdź integrację falownika.
- **Nierealna moc.** Czujnik jest w złej jednostce (na przykład mW zamiast W).

Alert "dane z czujników są podejrzane" przychodzi, gdy poważny problem trwa
ponad godzinę, więc nie musisz co chwilę zaglądać na pulpit.

Potem sprawdź ręcznie:

- Status integracji to **OK**. Jeśli nie, atrybut `data_issues` czujnika statusu
  pokaże winowajcę.
- Wartości na diagramie zgadzają się z tym, co pokazuje falownik i licznik (moc
  PV, zużycie domu, pobór lub oddawanie, bateria). Najczęstszy błąd to
  odwrócony znak mocy sieci lub baterii.
- Bilans ma sens: produkcja plus pobór z sieci mniej więcej równa się zużyciu
  plus ładowanie baterii (różnica to straty).
- Stan naładowania baterii zgadza się z aplikacją falownika.

## Dni od 2 do 5: czy rekomendacje mają sens

Rekomendacje trafiają do **Logbooka** (Ustawienia, Logbook, szukaj
"SzychTech EMS") przy każdej zmianie, z uzasadnieniem. To jest Twój dziennik
próby. Raz dziennie przejrzyj go i odpowiedz na pytania:

| Pytanie | Co oznacza odpowiedź "nie" |
|---|---|
| Czy EMS zalecał magazynowanie nadwyżki z PV, gdy bateria miała miejsce? | zła konfiguracja pojemności lub limitów |
| Czy zalecał rozładowanie wieczorem, gdy dom pobierał z sieci? | zbyt wysoka rezerwa albo błędne dane o baterii |
| Czy przy cenach RCE zalecenia sprzedaży wypadały blisko szczytów cen? | źle dobrana minimalna różnica cen albo koszt zużycia baterii |
| Czy zalecał ładowanie z sieci tylko wtedy, gdy rzeczywiście miało się to opłacić? | brak prognozy PV, zła strefa taryfowa lub błędna cena zakupu |
| Czy zalecenia dotyczące auta nie wstrzymywały ładowania, gdy auto było potrzebne? | wyłącz przełącznik "Ładuj samochód tylko gdy tanio" |

Zrzuć też do pliku diagnostykę integracji
(**Urządzenia i usługi, SzychTech EMS, trzy kropki, Pobierz diagnostykę**) na
początku i na końcu próby, żeby mieć stan i ustawienia.

## Alerty na telefon

Alerty pojawiają się jako powiadomienia w Home Assistant, a także jako
zdarzenie `szychtech_ems_alert`. Prosta automatyzacja wysyła je na telefon z
aplikacją Home Assistant (podstaw nazwę własnej usługi `notify`):

```yaml
alias: SzychTech EMS - alert na telefon
trigger:
  - platform: event
    event_type: szychtech_ems_alert
action:
  - service: notify.mobile_app_twoj_telefon
    data:
      title: "{{ trigger.event.data.title }}"
      message: "{{ trigger.event.data.message }}"
```

## Kryteria sukcesu

Uznaj próbę za udaną, jeśli przez co najmniej trzy doby:

1. status był **OK** (poza krótkimi, zrozumiałymi przerwami),
2. rekomendacje w Logbooku dawały się uzasadnić tym, co działo się w domu,
3. żadna rekomendacja nie narażałaby sprzętu (na przykład ładowania
   naładowanej baterii),
4. alerty o szczycie cen były trafne.

Jeśli coś nie gra, zgłoś to na GitHubie razem z diagnostyką i fragmentem
Logbooka. Dopiero po udanej próbie ma sens myśleć o adapterze sprzętu
([STEROWANIE.md](STEROWANIE.md)), zaczynając od odczytów bez zapisów.
