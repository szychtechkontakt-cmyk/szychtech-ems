# SzychTech EMS - instrukcja konfiguracji

Konfiguracja odbywa się w interfejsie Home Assistant, bez edycji plików YAML.

## 1. Dodanie integracji

**Ustawienia, Urządzenia i usługi, Dodaj integrację, SzychTech EMS.**

W pierwszym kroku podajesz:

- **Nazwę** instalacji, na przykład "Dom" lub "Garaż". Z niej powstają nazwy
  urządzenia i encji. Dwie instalacje nie mogą mieć tej samej nazwy.
- **Źródło danych**:
  - **Symulacja** działa bez żadnego sprzętu. Wszystkie wartości są wirtualne i
    zawsze oznaczone jako symulowane. To dobry sposób, żeby poznać działanie
    systemu i pulpitu.
  - **Istniejące encje** korzysta z czujników, które masz już w Home Assistant.

## 2a. Symulacja

Opisujesz wirtualną instalację. Wartość 0 przy pojemności baterii albo mocy
ładowarki oznacza, że danego urządzenia nie ma. Limity przyłącza zostaw puste,
jeśli ich nie chcesz.

| Pole | Znaczenie | Domyślnie |
|---|---|---|
| Moc szczytowa PV | produkcja w południe w pogodny dzień | 6 kW |
| Bazowe zużycie domu | zużycie w nocy, szczyty rano i wieczorem są dodawane | 0,5 kW |
| Pojemność baterii | 0 oznacza brak baterii | 10 kWh |
| Początkowy, minimalny i maksymalny stan naładowania | granice pracy baterii | 50 %, 10 %, 95 % |
| Maksymalna moc ładowania i rozładowania | limity baterii | 5 kW |
| Sprawność | w każdą stronę, cykl pełny to jej kwadrat | 95 % |
| Limit poboru i oddawania do sieci | ograniczenia przyłącza | 11 kW, brak |
| Moc ładowarki EV | samochód ładuje się 18:00 do 22:00 | 7,4 kW |
| Ceny zakupu i sprzedaży energii | do rachunku kosztów i oszczędności | 0,95 i 0,30 |

Zmiana tych wartości w opcjach integracji uruchamia symulację od nowa.

## 2b. Istniejące encje

Wybierasz czujniki, które już masz. Jednostki (W, kW) są przeliczane
automatycznie.

| Pole | Co wskazać | Konwencja znaku |
|---|---|---|
| Moc produkcji PV | czujnik mocy | nigdy ujemna |
| Moc zużycia domu | zużycie bez ładowarki EV | nigdy ujemna |
| Moc sieci | czujnik mocy licznika | dodatnia przy poborze, ujemna przy oddawaniu |
| Moc baterii | czujnik mocy | dodatnia przy ładowaniu, ujemna przy rozładowaniu |
| Stan naładowania baterii | czujnik w procentach | 0 do 100 |
| Moc ładowarki EV | czujnik mocy | nigdy ujemna |
| Ceny zakupu i sprzedaży | czujnik ceny za kWh | opcjonalnie |

Jeżeli Twoje urządzenie liczy znaki odwrotnie, zaznacz:

- **Czujnik sieci pokazuje oddawanie jako dodatnie**,
- **Czujnik baterii pokazuje rozładowanie jako dodatnie**.

Czujniki muszą być różne: ten sam czujnik wybrany dwa razy jest błędem.
Wybór czujnika stanu naładowania wymaga podania pojemności baterii powyżej 0.

W drugim kroku ("Instalacja") podajesz parametry baterii i limity przyłącza.
EMS nie zakłada niczego za Ciebie: bez tych danych walidator nie zna granic,
które ma pilnować.

Dane, które są niedostępne (`unknown`, `unavailable`), nie są liczbą albo są
starsze niż 5 minut, nigdy nie prowadzą do komend. W takiej sytuacji status
integracji to **Ograniczone działanie**, a atrybut `data_issues` czujnika
statusu pokazuje, który czujnik zawodzi i dlaczego.

## 3. Strategie i ustawienia optymalizacji

Wybór i ustawienia znajdziesz na urządzeniu integracji.

**Strategia** (lista wyboru):

- **Maksymalna autokonsumpcja**: bateria pokrywa nadwyżki i niedobory domu,
  w granicach minimalnego i maksymalnego stanu naładowania.
- **Minimalizacja kosztów**: ładowanie z sieci, gdy energia jest tania,
  rozładowanie, gdy jest droga. Wymaga ceny energii z sieci: w trybie
  istniejących encji wskaż czujnik ceny, inaczej rekomendacją będzie
  informacja o braku danych.
- **Priorytet ładowania EV**: nadwyżka z PV idzie najpierw do samochodu, a
  bateria obsługuje tylko dom.
- **Ochrona rezerwy baterii**: bateria nie jest rozładowywana poniżej
  ustawionej rezerwy.
- **Tryb zrównoważony**: łączy ochronę rezerwy z regułami kosztowymi.

**Liczby** (zmiana działa od razu i jest zapamiętywana):

- **Rezerwa baterii**: dolna granica rozładowania w strategiach *Ochrona
  rezerwy* i *Zrównoważona* (domyślnie 30 %). Pozostałe strategie schodzą do
  minimalnego stanu naładowania z konfiguracji.
- **Cena energii taniej**: przy cenie nie wyższej niż ta opłaca się ładować z
  sieci (domyślnie 0,60).
- **Cena energii drogiej**: przy cenie nie niższej niż ta opłaca się
  rozładowywać (domyślnie 1,20).

Cena "droga" musi być wyższa niż "tania". Niepoprawna wartość jest odrzucana
z komunikatem.

## 4. Tryb sterowania i zatrzymanie

- **Tryb sterowania**: *Tylko monitorowanie* (domyślny), *Rekomendacje* albo
  *Sterowanie symulowane*. W żadnym z nich nic nie trafia do prawdziwych
  urządzeń. Sterowanie symulowane zmienia tylko pracę wirtualnej instalacji.
- **Zatrzymaj EMS**: przełącznik, który blokuje wszelkie sterowanie. Jego stan
  jest zapamiętywany, więc zatrzymany EMS po restarcie nadal jest zatrzymany.
- **Stan sterowania**: czujnik pokazujący, co robi bramka komend i dlaczego
  każda komenda została wysłana, zmniejszona albo zablokowana.

Pełny opis zasad: [STEROWANIE.md](STEROWANIE.md).

## 5. Encje, które powstają

Na głównym urządzeniu: status, tryb pracy, źródło danych, rekomendacja z
uzasadnieniem, zalecana moc baterii, wynik kontroli bezpieczeństwa, stan
sterowania, diagram przepływu energii (wersja szeroka i na telefon), wybór
strategii i trybu sterowania, przełącznik zatrzymania oraz ustawienia
optymalizacji. W trybie symulacji dodatkowe urządzenie "<nazwa> simulation"
zawiera wirtualne pomiary, sumy energii, koszty i oszczędności. W trybie
istniejących encji na głównym urządzeniu powstają znormalizowane czujniki
(W, %, stałe znaki), na których opiera się pulpit, niezależnie od jednostek i
znaków Twoich czujników.

## 6. Pulpit przepływów energii

Instrukcja jest w [INSTALACJA.md](INSTALACJA.md) (sekcja o motywie i pulpicie).

## 7. Najczęstsze problemy

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| Status "Ograniczone działanie" | Sprawdź atrybut `data_issues` czujnika statusu. Najczęściej czujnik jest niedostępny albo ma nieobsługiwaną jednostkę. |
| Brak rekomendacji | Brakuje świeżych danych albo bateria nie jest skonfigurowana. Uzasadnienie podaje czujnik rekomendacji. |
| Odwrócone strzałki i znaki | Zaznacz odpowiednią opcję odwrócenia znaku (punkt 2b). |
| Pulpit wskazuje nieistniejące encje | Wyeksportuj pulpit ponownie (identyfikatory zależą od języka HA i nazwy instalacji). |
| Napisy w pulpicie po angielsku | Język pulpitu to język HA. Usługa eksportu ma pole `language`. |
