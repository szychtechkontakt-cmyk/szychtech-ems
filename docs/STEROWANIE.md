# SzychTech EMS - bezpieczeństwo i sterowanie

> **W wersji 0.1.0 nic nie jest wysyłane do prawdziwych urządzeń.** Nie ma
> adaptera sprzętu, rzeczywistego sterowania nie da się wybrać ani uzbroić, a
> każdy start Home Assistant zaczyna od trybu monitorowania. Ten dokument opisuje
> zasady, które są już wbudowane i będą obowiązywały, gdy rzeczywiste sterowanie
> powstanie.

SzychTech EMS jest warstwą programową. **Nie zastępuje zabezpieczeń
sprzętowych, ograniczeń falownika ani systemu BMS baterii.** Jeśli EMS
zawiedzie, sprzęt musi sam zachować się bezpiecznie.

## Droga każdej komendy

```
optymalizator  ->  walidator bezpieczeństwa  ->  bramka komend  ->  adapter  ->  urządzenie
 (proponuje)       (sprawdza i może           (decyduje, czy       (tłumaczy na
                    zmniejszyć lub odrzucić)    w ogóle wysłać)      rejestry lub MQTT)
```

Żaden element nie ufa poprzedniemu. Optymalizator nie zna limitów sprzętu,
walidator nie wysyła niczego, adapter niczego nie ocenia.

## Tryby pracy

| Tryb | Co robi | Co trafia do urządzeń |
|---|---|---|
| Tylko monitorowanie | mierzy i liczy plan | nic |
| Rekomendacje | liczy plan i tłumaczy, co należałoby zrobić | nic, decyzję podejmujesz Ty |
| Sterowanie symulowane | wysyła komendy do urządzenia wirtualnego, które steruje wirtualną instalacją | nic (tylko symulacja) |
| Rzeczywiste sterowanie | wymaga adaptera sprzętu i świadomego uzbrojenia | **niedostępne w tej wersji** |

Domyślny tryb to *Tylko monitorowanie*. Zmiana trybu zawsze rozbraja
sterowanie i oddaje urządzenia ich własnej logice.

## Niezależny walidator bezpieczeństwa

Walidator sprawdza każdą komendę względem świeżych pomiarów i twardych limitów.
Wynik to zatwierdzenie, zmniejszenie do bezpiecznej wartości albo odrzucenie.

- bateria jest skonfigurowana,
- stan naładowania, produkcja PV i zużycie są znane i nie starsze niż 5 minut,
- brak ładowania przy maksymalnym stanie naładowania i rozładowania przy
  minimalnym,
- moc w granicach możliwości baterii (ładowanie i rozładowanie osobno),
- moc w granicach falownika: port baterii oraz strona AC, z uwzględnieniem
  produkcji PV,
- skutek dla przyłącza: pobór i oddawanie w granicach limitów sieci.

Komendy, które nie przeszły walidacji, nigdy nie docierają do bramki jako
możliwe do wysłania. Powód jest widoczny w czujniku stanu sterowania.

## Bramka komend

Bramka dokłada reguły operacyjne:

- **Tryb.** W trybie monitorowania i rekomendacji nic nie jest wysyłane.
  Sterowanie symulowane trafia wyłącznie do urządzenia wirtualnego.
- **Uzbrojenie.** Rzeczywiste sterowanie wymaga trzech rzeczy naraz: wybranego
  trybu, adaptera prawdziwego sprzętu i wpisania dokładnej frazy potwierdzającej.
  Zmiana trybu, ręczne zatrzymanie i każdy restart zdejmują uzbrojenie.
- **Ręczne zatrzymanie.** Przełącznik **Zatrzymaj EMS** blokuje wszystkie komendy
  i oddaje urządzenia ich własnej logice. Zatrzymanie przetrwa restart.
- **Brak aktualnych danych.** Przy danych starszych niż 5 minut nic nie jest
  wysyłane.
- **Awaria komunikacji.** Po trzech nieudanych wysyłkach z rzędu bramka
  wstrzymuje komendy, oddaje urządzenia ich własnej logice i próbuje ponownie
  dopiero po 5 minutach. Komendy nie są wysyłane "na ślepo".
- **Ochrona przed powtarzaniem.** Niezmieniona wartość (w granicach 50 W) nie
  jest wysyłana ponownie, poza odświeżeniem co 5 minut. Zwiększanie mocy jest
  ograniczone do jednej zmiany na minutę, a zmniejszanie jest zawsze od razu.
- **Bezpieczny stan po restarcie.** Po restarcie Home Assistant tryb to
  monitorowanie, uzbrojenia nie ma, a przywrócone ręczne zatrzymanie działa
  zanim przetworzona zostanie jakakolwiek komenda. Przy wyładowaniu lub
  przeładowaniu integracji urządzenia są oddawane ich własnej logice.

## Adaptery urządzeń (szkielety)

Adapter jest jedyną warstwą, która rozmawia ze sprzętem. Urządzenia różnią się
rejestrami, skalą, znakami i kolejnością słów, więc **nic nie zakłada, że
rejestry są takie same**. Każde urządzenie opisuje własny profil.

- **Modbus TCP i RTU** (`engine/adapters/modbus.py`): profil określa adres,
  typ (16 lub 32 bity), skalę, znak, kolejność słów i dozwolony zakres każdego
  rejestru, a także zapisy włączające i zwalniające zdalne sterowanie. Po
  zapisie wartość jest odczytywana i porównywana. Wartość spoza zakresu
  urządzenia jest odrzucana przed wysłaniem.
- **MQTT** (`engine/adapters/mqtt.py`): profil określa tematy, format ładunku
  (tekst lub JSON), skalę i znak. Tematy nie mogą zawierać symboli wieloznacznych.
  Komendy nigdy nie są publikowane z flagą *retain*, żeby po restarcie brokera
  nie wróciła stara komenda.
- **Symulowany**: zapamiętuje komendy i niczego nie dotyka.

Transport (klient Modbus, klient MQTT) jest wstrzykiwany, więc silnik pozostaje
czystym Pythonem bez zależności. **Nie dołączono profili prawdziwych
urządzeń**, bo błędny rejestr w falowniku jest niebezpieczny. Przykład
struktury profilu: [PRZYKLADY.md](PRZYKLADY.md).

## Czego jeszcze nie ma

- adaptera podłączonego do Home Assistant (klient Modbus i MQTT, konfiguracja
  w interfejsie),
- profili sprawdzonych na prawdziwych urządzeniach,
- uzbrajania rzeczywistego sterowania w interfejsie,
- testów na prawdziwym sprzęcie.

## Wymagania przed włączeniem rzeczywistego sterowania w przyszłości

Zanim to powstanie, powinny być spełnione wszystkie punkty:

1. Profil urządzenia pochodzi z jego dokumentacji i został sprawdzony na tym
   modelu, najlepiej najpierw z odczytami bez zapisów.
2. Testy bramki i walidatora przechodzą, w tym przypadki awarii komunikacji.
3. Urządzenie ma własne zabezpieczenia, a komendy EMS mieszczą się w nich z
   zapasem.
4. Zdalne sterowanie da się wyłączyć na urządzeniu niezależnie od EMS.
5. Użytkownik zna i potrafi użyć przełącznika **Zatrzymaj EMS**.
