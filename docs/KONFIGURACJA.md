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
- **Ceny rynkowe (RCE)**: kupno, magazynowanie i sprzedaż według cen RCE z PSE
  (opis w punkcie 4).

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

## 4. Ceny rynkowe RCE: kupno i sprzedaż według cen

RCE (Rynkowa Cena Energii) to cena publikowana przez PSE dla każdego kwadransa,
w zł za MWh. Ceny na kolejną dobę pojawiają się po godzinie 14. Z RCE korzysta
strategia **Ceny rynkowe (RCE)**, która rekomenduje, kiedy sprzedawać,
magazynować albo kupować energię.

**To jedyna funkcja, która łączy się z internetem.** Jest wyłączona, dopóki jej
nie włączysz przełącznikiem **Używaj cen RCE**. Po włączeniu EMS pobiera dane z
publicznego API PSE (`api.raporty.pse.pl`) nie częściej niż co 30 minut. Bez
kont i bez wysyłania jakichkolwiek Twoich danych.

Ustawienia (na urządzeniu integracji):

- **Używaj cen RCE**: przełącznik. Stan jest zapamiętywany po restarcie.
- **Cena zakupu**: *Stała (taryfa)* (domyślnie) albo *RCE plus narzut*.
  Stała cena to ta z konfiguracji (symulacja) lub z czujnika ceny (istniejące
  encje). Przy taryfie dynamicznej wybierz *RCE plus narzut*.
- **Narzut do ceny zakupu (RCE)**: ile zł za kWh dodać do RCE (dystrybucja,
  opłaty), tylko przy *RCE plus narzut*. Domyślnie 0,45. Ustaw własną wartość.
- **Mnożnik ceny sprzedaży (RCE)**: cena sprzedaży to RCE razy ten mnożnik
  (domyślnie 1,0). Cena sprzedaży nigdy nie jest ujemna: przy ujemnym RCE
  oddawanie nic nie daje.
- **Minimalna różnica cen**: o ile złotych za kWh musi się opłacać dana
  operacja, żeby EMS ją zalecił (domyślnie 0,15). Im wyższa, tym rzadziej EMS
  zaleca sprzedaż z magazynu i ładowanie z sieci.

Czujniki: **Cena RCE** (zł za MWh) z listą godzin w atrybutach, **Cena zakupu
teraz** i **Cena sprzedaży teraz** (zł za kWh) oraz **Status RCE** (*Wyłączone*,
*Jeszcze brak danych*, *Błąd pobierania*, *Nieaktualne*, *OK*). Atrybuty ceny RCE
zawierają najtańsze i najdroższe godziny (znak `+1` oznacza jutro).

Co zaleca strategia (zawsze z uwzględnieniem sprawności magazynu w obu
kierunkach i minimalnej różnicy cen):

| Sytuacja | Zalecenie |
|---|---|
| Nadwyżka z PV, a magazynowanie da później więcej niż sprzedaż teraz | **Zmagazynuj na później** |
| Nadwyżka z PV, a sprzedaż teraz jest lepsza | **Sprzedaj nadwyżkę teraz** |
| Cena sprzedaży niedodatnia, jest miejsce w magazynie | **Ładuj zamiast oddawać** |
| Cena ujemna i magazyn pełny | ostrzeżenie: rozważ ograniczenie produkcji PV |
| Cena bliska najlepszej w ciągu doby, a uzupełnienie wyraźnie tańsze | **Sprzedaj z magazynu w szczycie** |
| Teraz tanio i opłaca się to później zużyć lub sprzedać | **Ładuj z sieci na szczyt cen** |
| Deficyt, a wyraźnie droższy okres dopiero nadchodzi | wstrzymanie magazynu |

Rezerwa baterii obowiązuje także w tej strategii. Rekomendacja przechodzi przez
niezależny walidator (limity baterii, falownika i przyłącza) i bramkę komend, jak
każda inna. Gdy nie ma aktualnych cen (wyłączone, błąd pobierania, nieaktualne),
EMS działa jak przy autokonsumpcji i mówi o tym w uzasadnieniu.

Dwie uwagi o ostrożności:

- To model **uproszczony**: nie zna warunków rozliczeń (na przykład zasad
  depozytu prosumenta) ani prognozy produkcji PV. Zalecenia sprzedaży z magazynu
  i ładowania z sieci traktuj jako propozycję i sprawdź je na własnych
  rachunkach. Zwiększ minimalną różnicę cen, jeśli chcesz ostrożniej.
- Jeżeli PSE nie odpowiada, EMS ponawia próbę po 5 minutach i do tego czasu
  używa ostatnich pobranych cen, dopóki obejmują bieżącą chwilę.

## 5. Tryb sterowania i zatrzymanie

- **Tryb sterowania**: *Tylko monitorowanie* (domyślny), *Rekomendacje* albo
  *Sterowanie symulowane*. W żadnym z nich nic nie trafia do prawdziwych
  urządzeń. Sterowanie symulowane zmienia tylko pracę wirtualnej instalacji.
- **Zatrzymaj EMS**: przełącznik, który blokuje wszelkie sterowanie. Jego stan
  jest zapamiętywany, więc zatrzymany EMS po restarcie nadal jest zatrzymany.
- **Stan sterowania**: czujnik pokazujący, co robi bramka komend i dlaczego
  każda komenda została wysłana, zmniejszona albo zablokowana.

Pełny opis zasad: [STEROWANIE.md](STEROWANIE.md).

## 6. Encje, które powstają

Na głównym urządzeniu: status, tryb pracy, źródło danych, rekomendacja z
uzasadnieniem, zalecana moc baterii, wynik kontroli bezpieczeństwa, stan
sterowania, diagram przepływu energii (wersja szeroka i na telefon), wybór
strategii i trybu sterowania, przełącznik zatrzymania, przełącznik i czujniki
cen RCE oraz ustawienia optymalizacji i cen. W trybie symulacji dodatkowe urządzenie "<nazwa> simulation"
zawiera wirtualne pomiary, sumy energii, koszty i oszczędności. W trybie
istniejących encji na głównym urządzeniu powstają znormalizowane czujniki
(W, %, stałe znaki), na których opiera się pulpit, niezależnie od jednostek i
znaków Twoich czujników.

## 7. Pulpit przepływów energii

Instrukcja jest w [INSTALACJA.md](INSTALACJA.md) (sekcja o motywie i pulpicie).

## 8. Najczęstsze problemy

| Objaw | Przyczyna i rozwiązanie |
|---|---|
| Status "Ograniczone działanie" | Sprawdź atrybut `data_issues` czujnika statusu. Najczęściej czujnik jest niedostępny albo ma nieobsługiwaną jednostkę. |
| Brak rekomendacji | Brakuje świeżych danych albo bateria nie jest skonfigurowana. Uzasadnienie podaje czujnik rekomendacji. |
| Status RCE "Błąd pobierania" | PSE nie odpowiada albo odpowiedź jest nieprawidłowa. Treść błędu jest w atrybucie `error` statusu. EMS ponawia próbę po 5 minutach. |
| Status RCE "Nieaktualne" | Pobrane ceny nie obejmują bieżącej chwili (długa przerwa w pobieraniu). EMS działa jak przy autokonsumpcji. |
| Strategia rynkowa nic nie zaleca | Włącz **Używaj cen RCE** i sprawdź, czy status RCE to *OK*. Bez cen strategia działa jak autokonsumpcja. |
| Odwrócone strzałki i znaki | Zaznacz odpowiednią opcję odwrócenia znaku (punkt 2b). |
| Pulpit wskazuje nieistniejące encje | Wyeksportuj pulpit ponownie (identyfikatory zależą od języka HA i nazwy instalacji). |
| Napisy w pulpicie po angielsku | Język pulpitu to język HA. Usługa eksportu ma pole `language`. |
