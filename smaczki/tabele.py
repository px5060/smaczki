"""Tabele lig i statystyki drużyn – panel „📊 Tabela i statystyki” w karcie meczu (na prośbę użytkownika).

Z naszych danych, bez kursów i bez dodatkowego API. Osobno od smaczków: nie wpływa na serie ani typy meczów.
Tabela bieżącego sezonu (ostatniego z wynikami) po wszystkich rozegranych meczach w danych.
Kolejność: piłka – punkty, różnica bramek, bramki (bez punktów odjętych karnie); NHL – punkty, mniej meczów,
wygrane; NBA/MLB/NFL – odsetek wygranych, wygrane (cała liga razem, bez podziału na konferencje i dywizje).

Wiersz tabeli: [drużyna, W, R, P, zdobyte, stracone, W u siebie, R, P, W na wyjeździe, R, P, forma (5 ostatnich,
najnowszy na końcu)]. R: piłka – remisy; NHL – porażki po dogrywce lub karnych (1 pkt); NBA/MLB/NFL – remisy.
"""
import json

FORMA = 5


def _wynik(rodzaj, gz, gs, koniec):
    """Litera dla drużyny: W (wygrana), R (remis / NHL: porażka po dogrywce lub karnych), P (porażka)."""
    if gz > gs:
        return "W"
    if gz == gs:
        return "R"
    return "R" if rodzaj == "nhl" and koniec in ("OT", "SO") else "P"


def wiersze(mecze, rodzaj):
    """mecze – chronologicznie (gospodarz, gość, gole gospodarza, gole gościa, koniec meczu);
    rodzaj – "pilka", "nhl" albo "proc" (NBA, MLB, NFL). Zwraca wiersze tabeli w kolejności miejsc."""
    t = {}
    for h, v, gh, gv, koniec in mecze:
        for druz, gz, gs, przes in ((h, gh, gv, 6), (v, gv, gh, 9)):
            w = t.setdefault(druz, [druz, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, 0, ""])
            lit = _wynik(rodzaj, gz, gs, koniec)
            i = "WRP".index(lit)
            w[1 + i] += 1
            w[przes + i] += 1
            w[4] += gz
            w[5] += gs
            w[12] = (w[12] + lit)[-FORMA:]

    def klucz(w):
        m = w[1] + w[2] + w[3]
        if rodzaj == "pilka":
            return (-(3 * w[1] + w[2]), -(w[4] - w[5]), -w[4], w[0])
        if rodzaj == "nhl":
            return (-(2 * w[1] + w[2]), m, -w[1], -(w[4] - w[5]), w[0])
        return (-((w[1] + w[2] / 2) / m if m else 0), -w[1], w[0])

    return sorted(t.values(), key=klucz)


def tabela(nazwa, sezon, mecze, rodzaj, gole):
    """Tabela do strony (JSON): nazwa ligi, sezon, data ostatniego meczu, rodzaj, nazwa „goli”, wiersze."""
    mecze = sorted(mecze, key=lambda m: m[0])
    po = mecze[-1][0] if mecze else None
    return {"n": nazwa, "s": sezon, "po": f"{po:%d.%m.%Y}" if po else "", "r": rodzaj, "g": gole,
            "w": wiersze([m[1:] for m in mecze], rodzaj)}


def pilka(lista):
    """Tabele lig piłkarskich {kod ligi: tabela} – bieżący sezon każdej włączonej ligi z historii kraju."""
    out = {}
    for dane in lista:
        h = dane.hist
        for liga in dane.ligi:
            g = h[h.tier == liga.poziom]
            if not len(g):
                continue
            sezon = int(g.Season.max())
            g = g[g.Season == sezon].sort_values("Date", kind="stable")
            mecze = [(d.date(), a, b, int(x), int(y), "")
                     for d, a, b, x, y in zip(g.Date, g.home, g.visitor, g.hgoal, g.vgoal)]
            out[liga.kod] = tabela(liga.nazwa, f"{sezon}/{(sezon + 1) % 100:02d}", mecze, "pilka", "Bramki")
    return out


def sport(sp, gry, opis_sezonu):
    """Tabela sportu (NHL, NBA, MLB, NFL) – bieżący sezon z meczów z wynikiem; None, gdy brak meczów."""
    rozegrane = [m for m in gry if m.wynik]
    if not rozegrane:
        return None
    sezon = max(m.sezon for m in rozegrane)
    mecze = [(m.data, m.h, m.v, m.wynik[0], m.wynik[1], m.wynik[2]) for m in rozegrane if m.sezon == sezon]
    return tabela(sp.liga, opis_sezonu(sp, sezon), mecze, sp.rodzaj_tabeli, sp.gole)


def js(tabele):
    """Tabele jako stała JavaScript na stronie (bezpieczna w <script>)."""
    return json.dumps(tabele, ensure_ascii=False, separators=(",", ":"), default=str).replace("</", "<\\/")


def html(klucz, tytul="📊 Tabela i statystyki"):
    """Panel w karcie meczu (porównanie obu drużyn + cała tabela) albo pod ligą (sama tabela, tytul="📊 Tabela
    ligi"); treść dopisuje skrypt strony (TABELE_JS) przy pierwszym otwarciu."""
    return f'<details class="tab" data-t="{klucz}"><summary>{tytul}</summary><div class="tabw"></div></details>'
