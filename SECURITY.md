# Polityka bezpieczeństwa

## Zakres

SzychTech EMS to oprogramowanie, które w przyszłości może sterować sprzętem
energetycznym. Dlatego błędy bezpieczeństwa traktujemy poważnie, a **szczególnie
te, które mogłyby doprowadzić do wysłania komendy do urządzenia wbrew
zasadom opisanym w [docs/STEROWANIE.md](docs/STEROWANIE.md)**, na przykład:

- ominięcie walidatora bezpieczeństwa albo bramki komend,
- włączenie rzeczywistego sterowania bez świadomego uzbrojenia,
- wysłanie komendy na podstawie braku danych albo nieaktualnych danych,
- zachowanie po restarcie inne niż bezpieczny stan wyjściowy.

W wersji 0.1.0 nie istnieje adapter prawdziwego sprzętu, więc nic nie jest
wysyłane do urządzeń.

## Obsługiwane wersje

Poprawki bezpieczeństwa trafiają do najnowszego wydania.

## Zgłaszanie podatności

Nie zgłaszaj podatności w publicznym zgłoszeniu (issue). Użyj prywatnego
zgłoszenia na GitHubie: **Security, Report a vulnerability** w repozytorium
https://github.com/szychtechkontakt-cmyk/szychtech-ems albo napisz na adres
szychtechkontakt@gmail.com. Podaj wersję, kroki odtworzenia i skutek.

Odpowiadamy na zgłoszenia najszybciej, jak to możliwe. Po poprawce opisujemy
problem w liście zmian.

## Ważne zastrzeżenie

Oprogramowanie jest dostarczane "tak jak jest", bez gwarancji. Nie zastępuje
zabezpieczeń sprzętowych, ograniczeń falownika ani systemu BMS. Urządzenia
energetyczne muszą mieć własne, certyfikowane zabezpieczenia.
