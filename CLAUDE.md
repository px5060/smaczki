# smaczki

Aplikacja „Smaczki meczowe” (Python; 4 ligi angielskie + La Liga, Serie A, Bundesliga 1–2, Ligue 1, Eredivisie; włączane w `ligi.json`):
serie w pojedynkach par, typ meczu, ostateczna predykcja,
strona na GitHub Pages odświeżana przez GitHub Actions (`.github/workflows/smaczki.yml`). Opis i reguły: `README.md`.

- Rozmowa po polsku. Zmiany przez PR; PR scalany dopiero po słowie „scal” od użytkownika.
- Sesje w chmurze: środowisko „Smaczki meczowe” (dostęp do football-data.co.uk).
- Przed commitem: `python -m unittest discover -s tests -t .` (testy na archiwum potrzebują `dane/<kraj>.csv`:
  `python -m smaczki pobierz`).
- Progi i wagi tylko w `smaczki/config.py`. Po zmianie reguł serii przelicz `python -m smaczki skutecznosc`
  (zapisuje `smaczki/skutecznosc.json`, ok. 6 min) i zaktualizuj tabele w README.
- Użytkownik chce tylko serii z rzędu w pojedynkach tej pary (bez formy z innymi rywalami, bez rozkładów
  „X z ostatnich 10”, bez „pierwszy mecz od X lat”). Ostateczny typ = typ najdłuższej serii, potem najwyższy kurs.
- Kraje i ligi: `smaczki/config.py` (`KRAJE`: kody football-data, początek danych, pełna historia / wycinek),
  aliasy per kraj w `smaczki/aliasy/<kraj>.json`. Wycinek historii: bez „nigdy”, z „(dane od X)”, waga × 0,5.
  Kraje: Anglia, Hiszpania, Włochy, Niemcy, Francja, Holandia (innych nie dodawać bez prośby). Brakujący sezon
  w archiwum (Francja 1937/38, `Kraj.brak`): seria, która go obejmuje – zastrzeżenie zamiast „nigdy”.
- Hokej (NHL, `smaczki/hokej.py`, na prośbę użytkownika): pasek „🏒 Hokej · NHL” pod kafelkami krajów, dane z oficjalnego
  API NHL (api-web.nhle.com), serie par jak w piłce (wygrana/remis po 60 min, wygrana z dogrywką, bez porażki w 60 min,
  ±5,5 gola), tylko sezon zasadniczy; progi `HOKEJ_*` w config.
- Koszykówka (NBA, `smaczki/kosz.py`, na prośbę użytkownika): pasek „🏀 Koszykówka · NBA” pod hokejem; archiwum
  FiveThirtyEight do 2014/15 + Basketball-Reference od 2015/16 (strony miesięcy, co 3,5 s – ich limit 20/min);
  jedna seria: wygrana z dogrywką; progi `KOSZ_*`. Wspólny silnik i wygląd innych sportów: `smaczki/sporty.py`.
  Minione dni NHL/NBA: linia bilansu nad kafelkami, w panelu listy „✔ Przetrwały / ✘ Padły”. Strona zapisuje `stan.json`
  (mecze czekające na wynik); „Czekanie na terminarz” (`.github/wyniki.py`) odświeża stronę, gdy źródło ma już wynik.
- Baseball (MLB, `smaczki/mlb.py`) i futbol amerykański (NFL, `smaczki/nfl.py`), na prośbę użytkownika: paski pod NBA,
  w dniu bez meczów szary pasek „najbliższe: … ›” (przejście do dnia), poza sezonem „przerwa między sezonami”. MLB – oficjalne API statsapi.mlb.com (od 1901); NFL – FiveThirtyEight
  nfl-elo-game (1920–1998) + nflverse (od 1999, z kursami na zwycięzcę; Pro-Football-Reference blokuje automaty).
  Jedna seria: wygrana; progi `MLB_*`, `NFL_*`.
- 📊 Tabela i statystyki (na prośbę użytkownika, `smaczki/tabele.py`): w karcie meczu porównanie drużyn (miejsce, punkty,
  bilans, bramki, u siebie / na wyjeździe, forma 5 meczów) + cała tabela; pod ligą „📊 Tabela ligi”. Z naszych danych,
  bez kursów (użytkownik sprawdza je u bukmachera; ewentualnie później). Osobno od smaczków – nie wpływa na serie i typy.
- Strona: kalendarz dni, w dniu kafelki krajów (★ = liczba meczów ze smaczkami), po kliknięciu ligi kraju.
  Minione dni (7): smaczki sprzed meczu + wynik, ✔ seria utrzymała się / ✘ padła.
- Tylko mecze ligowe. Puchary/baraże/Tarcza Wspólnoty – na razie nie (archiwum tylko do 2019, brak darmowego
  bieżącego źródła; wróć do tematu tylko na prośbę użytkownika, np. z płatnym kluczem API-Football).
