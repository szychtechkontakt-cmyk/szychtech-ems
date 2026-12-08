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

Dwa dodatkowe, opcjonalne pola dotyczą prognozy PV: **energia jeszcze oczekiwana
dziś** i **energia oczekiwana jutro** (czujniki energii w Wh lub kWh, na przykład
z Forecast.Solar albo Solcast). Prognoza PV pozwala strategii rynkowej zauważyć, że słońce samo napełni
magazyn za darmo: wtedy EMS nie zaleca ładowania z sieci na szczyt cen, a
sprzedaż z magazynu w szczycie jest bardziej opłacalna. Czujnik, który nie
odświeżał się od ponad 6 godzin albo ma nieprawidłową wartość, jest ignorowany.
W symulacji prognoza pochodzi z modelu słońca.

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
  rozładowanie, gdy jest droga, a pomiędzy progami magazyn czeka na drogie
  godziny. Przy taryfie strefowej progami są ceny stref (ładowanie z sieci
  tylko wtedy, gdy ich różnica pokrywa straty, zużycie baterii i minimalną
  różnicę cen); przy cenie zakupu *RCE plus narzut* obowiązują Twoje progi.
  Wymaga ceny energii z sieci: w trybie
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
  rezerwy*, *Zrównoważona* i *Ceny rynkowe* (domyślnie 30 %). Pozostałe
  strategie schodzą do minimalnego stanu naładowania z konfiguracji.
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
  depozytu prosumenta), a prognozę PV uwzględnia tylko w przybliżeniu. Zalecenia
  sprzedaży z magazynu i ładowania z sieci traktuj jako propozycję i sprawdź je na własnych
  rachunkach. Zwiększ minimalną różnicę cen, jeśli chcesz ostrożniej.
- Jeżeli PSE nie odpowiada, EMS ponawia próbę po 5 minutach i do tego czasu
  używa ostatnich pobranych cen, dopóki obejmują bieżącą chwilę.

### Taryfa strefowa i koszt zużycia baterii

- **Taryfa**: *Jedna cena przez całą dobę* (domyślnie), *Dwie strefy (jak G12)*
  albo *Dwie strefy, weekendy tanio (jak G12w)*. Przy strefach EMS zna cenę
  zakupu godzina po godzinie i może zalecać ładowanie w taniej strefie (na
  przykład na wieczorny szczyt RCE), a strategia kosztowa liczy progi według
  aktualnej strefy.
- **Cena w strefie taniej** i **Cena w strefie drogiej**: Twoje ceny zakupu.
- **Godziny strefy taniej**: na przykład `22-6,13-15` (zakres od pierwszej
  godziny do ostatniej bez niej, może przechodzić przez północ). **Wpisz
  godziny swojego operatora**, bo różnią się między dostawcami. Niepoprawny zapis
  jest odrzucany z komunikatem.
- **Koszt zużycia baterii**: ile złotych kosztuje zużycie baterii na każdą kWh
  przepustowości (cena baterii dzielona przez energię, którą przepuści w całym
  życiu). Dodaje się do minimalnej różnicy cen przy każdej operacji, która
  cyklicznie ładuje i rozładowuje baterię, więc EMS nie zaleca cykli za grosze.
  Domyślnie 0,10. Ustaw własną wartość.

### Ładowanie samochodu według cen i powiadomienia

- **Ładuj samochód tylko gdy tanio** (domyślnie wyłączone): EMS zaleca
  wstrzymanie ładowania auta, gdy energia jest teraz droga, a wyraźnie tańsze
  godziny dopiero nadejdą. Nigdy nie wstrzymuje ładowania zasilanego nadwyżką z
  PV. Wymaga cen rynkowych. To rekomendacja (jak wszystko w tej wersji), więc
  ładowarką nic nie jest sterowane.
- **Powiadomienia** (domyślnie włączone): alerty pojawiają się też jako
  powiadomienia w Home Assistant. Zdarzenie `szychtech_ems_alert` jest wysyłane
  zawsze, więc automatyzacje działają niezależnie od tego przełącznika.
- **Próg alertu ceny**: alert "szczyt cen jutro" pojawia się, gdy najlepsza
  jutrzejsza cena sprzedaży osiągnie tę wartość (domyślnie 1,50 zł za kWh).

Pozostałe alerty: brak cen RCE przez ponad godzinę oraz czujniki bez użytecznych
danych przez ponad 10 minut. Każdy alert pojawia się raz i znika, gdy przyczyna
ustąpi. Przykład automatyzacji wysyłającej alerty na telefon:
[PILOT.md](PILOT.md).

### Dziennik rekomendacji i panel Energia

- Każda zmiana głównej rekomendacji jest zdarzeniem `szychtech_ems_recommendation`
  widocznym w **Logbooku** razem z uzasadnieniem. To dziennik, z którego
  korzystasz przy [próbie na własnej instalacji](PILOT.md).
- **Panel Energia**: czujniki energii (kWh, tylko rosnące) można dodać w
  Ustawienia, Pulpity, Energia. W symulacji są na urządzeniu "<nazwa>
  simulation". W trybie istniejących encji EMS sam całkuje Twoje czujniki mocy w
  energię (PV, zużycie, pobór i oddawanie sieci, ładowanie i rozładowanie
  baterii, ładowarka EV) i zapamiętuje sumy po restarcie. Przerwy w danych
  dłuższe niż 10 minut nie są zliczane. Jeśli Twój falownik ma już własne
  czujniki energii, użyj raczej ich.

### Plan na 24 godziny, porównanie strategii i urządzenia

EMS odtwarza swój optymalizator godzina po godzinie dla przewidywanej
produkcji, zużycia i cen. To szacunek: niczego nie wysyła i jest tyle wart, ile
te przewidywania.

- **Kiedy powstaje**: zawsze w symulacji. Przy istniejących encjach wymaga
  czujników prognozy PV (reszta dnia i jutro) oraz czujnika zużycia domu. Cena
  zakupu musi być znana (czujnik ceny, taryfa strefowa albo *RCE plus narzut*).
- **Wynik**: koszt zakupu minus przychód ze sprzedaży, plus zużycie baterii,
  minus wartość energii, która w magazynie przybyła. Mniej to lepiej, liczba
  ujemna oznacza zysk.
- **Porównanie strategii** liczy te same godziny każdą strategią. Wynik z jednej
  doby nie przesądza, która strategia jest lepsza przez cały rok.
- **Urządzenia**: najtańszy ciągły przedział na start (bojler 2 kW przez 3 h,
  pralka 0,8 kW przez 2 h, zmywarka 1,2 kW przez 2 h, pompa ciepła 1,5 kW przez
  4 h). Moce i czasy są przyjęte na stałe i służą do porównania godzin.
- **Ładowanie samochodu** jest w planie przyjęte tak, jak się spodziewamy; plan
  go nie przesuwa. Przy istniejących encjach nie jest przewidywane.
- **Prognoza zużycia**: średnia z ostatnich 28 dni z długoterminowych statystyk
  czujnika zużycia (czujnik musi mieć statystyki, a Home Assistant rejestrator),
  osobno dni robocze i weekendy. Bez wystarczającej historii plan przyjmuje
  bieżące zużycie. Źródło pokazuje atrybut `consumption_source`.
- Przy znanej prognozie zużycia strategie kosztowe kupują prąd w tanich
  godzinach tylko wtedy, gdy magazyn nie ma jeszcze tyle, ile zabraknie w
  nadchodzących drogich godzinach.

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
