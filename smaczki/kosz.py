"""Koszykówka (NBA): dane i zasady serii – pasek „🏀 Koszykówka · NBA” w każdym dniu strony (silnik i wygląd: sporty.py).

Dane: do sezonu 2014/15 archiwum FiveThirtyEight (github.com/fivethirtyeight/data, nba-elo/nbaallelo.csv, od 1946/47),
od 2015/16 Basketball-Reference – strony miesięcy z terminarzem i wynikami (zapytania co KOSZ_PRZERWA_S s; zakończone
miesiące nie są pobierane ponownie, bieżący – najwyżej co KOSZ_ODSWIEZ_MIN min). Tylko sezon zasadniczy: bez play-in
i play-offów. Jedyna seria to wygrana (licząc dogrywkę) – w koszykówce nie ma remisów.
"""
import calendar
import csv
import datetime as dt
import html
import json
import os
import re
import sys
import time
from collections import Counter
from zoneinfo import ZoneInfo

from . import config as C
from . import sporty
from .data_loader import _pobierz
from .sporty import Mecz

PL, ET = ZoneInfo("Europe/Warsaw"), ZoneInfo("America/New_York")
MIESIACE = ["january", "february", "march", "april", "may", "june", "july", "august", "september", "october",
            "november", "december"]
# franczyza (klucz jak w archiwum FiveThirtyEight) -> aktualna nazwa; Basketball-Reference podaje pełne nazwy
NAZWA = {"Hawks": "Atlanta Hawks", "Celtics": "Boston Celtics", "Nets": "Brooklyn Nets", "Hornets": "Charlotte Hornets",
         "Bulls": "Chicago Bulls", "Cavaliers": "Cleveland Cavaliers", "Mavericks": "Dallas Mavericks",
         "Nuggets": "Denver Nuggets", "Pistons": "Detroit Pistons", "Warriors": "Golden State Warriors",
         "Rockets": "Houston Rockets", "Pacers": "Indiana Pacers", "Clippers": "Los Angeles Clippers",
         "Lakers": "Los Angeles Lakers", "Grizzlies": "Memphis Grizzlies", "Heat": "Miami Heat",
         "Bucks": "Milwaukee Bucks", "Timberwolves": "Minnesota Timberwolves", "Pelicans": "New Orleans Pelicans",
         "Knicks": "New York Knicks", "Thunder": "Oklahoma City Thunder", "Magic": "Orlando Magic",
         "Sixers": "Philadelphia 76ers", "Suns": "Phoenix Suns", "Trailblazers": "Portland Trail Blazers",
         "Kings": "Sacramento Kings", "Spurs": "San Antonio Spurs", "Raptors": "Toronto Raptors", "Jazz": "Utah Jazz",
         "Wizards": "Washington Wizards"}
FRANCZYZA = {v: k for k, v in NAZWA.items()}
POLA = ["sezon", "data", "start", "dom", "gosc", "dom_pkt", "gosc_pkt", "koniec"]
_ostatnie_zapytanie = [0.0]


# ---------- dane: archiwum FiveThirtyEight ----------

def wczytaj_archiwum(folder, pobierz=_pobierz):
    """Mecze sezonu zasadniczego NBA do sezonu KOSZ_BR_OD - 1 (plik pobierany raz do folder/nba/)."""
    plik = os.path.join(folder, "nba", "nbaallelo.csv")
    if not os.path.exists(plik):
        os.makedirs(os.path.dirname(plik), exist_ok=True)
        tresc = pobierz(C.KOSZ_ARCHIWUM_URL, timeout=180)
        with open(plik + ".tmp", "wb") as f:
            f.write(tresc)
        os.replace(plik + ".tmp", plik)
    out = []
    with open(plik, encoding="utf-8") as f:
        for x in csv.DictReader(f):
            sezon = int(x["year_id"]) - 1
            if x["lg_id"] != "NBA" or x["_iscopy"] != "0" or x["is_playoffs"] != "0" or sezon >= C.KOSZ_BR_OD:
                continue
            fr = "Hornets" if x["team_id"] == "CHH" else x["fran_id"]  # Charlotte 1988–2002 = dzisiejsze Hornets
            op = "Hornets" if x["opp_id"] == "CHH" else x["opp_fran"]
            m, d, r = map(int, x["date_game"].split("/"))
            t, o = (fr, x["pts"]), (op, x["opp_pts"])
            dom, gosc = (o, t) if x["game_location"] == "A" else (t, o)
            out.append({"sezon": sezon, "data": dt.date(r, m, d).isoformat(), "start": "", "dom": dom[0],
                        "gosc": gosc[0], "dom_pkt": dom[1], "gosc_pkt": gosc[1], "koniec": ""})
    return out


# ---------- dane: Basketball-Reference ----------

def _br(url, pobierz):
    czekaj = _ostatnie_zapytanie[0] + C.KOSZ_PRZERWA_S - time.monotonic()
    if czekaj > 0:
        time.sleep(czekaj)
    try:
        return pobierz(url).decode("utf-8", errors="replace")
    finally:
        _ostatnie_zapytanie[0] = time.monotonic()


def _komorka(wiersz, stat):
    m = re.search(rf'data-stat="{stat}"[^>]*>(.*?)</t[dh]>', wiersz, re.S)
    return html.unescape(re.sub(r"<[^>]+>", "", m.group(1))).strip() if m else ""


def miesiace_sezonu(tekst, rok_konca):
    """Miesiące sezonu z linków na stronie terminarza (w kolejności), np. ["october", …, "june"]; gdy miesiąc
    powtarza się w sezonie (2019/20: przerwa covidowa), link ma rok: "october-2019"."""
    out = []
    for m in re.findall(rf"/leagues/NBA_{rok_konca}_games-([a-z]+(?:-\d{{4}})?)\.html", tekst):
        if m.split("-")[0] in MIESIACE and m not in out:
            out.append(m)
    return out


def _start(data, tekst):
    """Godzina z Basketball-Reference („7:30p”, czas wschodni USA) -> czas polski (ISO) albo ""."""
    m = re.fullmatch(r"(\d{1,2}):(\d{2})\s*([ap])m?", tekst.strip().lower())
    if not m:
        return ""
    h = int(m.group(1)) % 12 + (12 if m.group(3) == "p" else 0)
    t = dt.datetime(data.year, data.month, data.day, h, int(m.group(2)), tzinfo=ET).astimezone(PL)
    return t.replace(tzinfo=None).isoformat(timespec="minutes")


def parsuj_miesiac(tekst, sezon):
    """(mecze sezonu zasadniczego z tabeli miesiąca, czy w tym miesiącu skończył się sezon zasadniczy).
    Koniec: wiersz „Playoffs” albo pierwszy mecz play-in. Nieznana drużyna – ValueError (nowa nazwa do NAZWA)."""
    tab = tekst[tekst.find('id="schedule"'):]
    tab = tab[:tab.find("</table>")]
    out, koniec, puchar = [], False, []
    for w in re.findall(r"<tr[^>]*>.*?</tr>", tab, re.S):
        if "Playoffs" in w and "thead" in w:
            koniec = True
            break
        d = _komorka(w, "date_game")
        if not d or d == "Date":
            continue
        uwagi = _komorka(w, "game_remarks")
        if uwagi == "Play-In Game":
            koniec = True
            break
        data = dt.datetime.strptime(d, "%a, %b %d, %Y").date()
        h, v = _komorka(w, "home_team_name"), _komorka(w, "visitor_team_name")
        if h not in FRANCZYZA or v not in FRANCZYZA:
            raise ValueError(f"Basketball-Reference: nieznana drużyna „{h if h not in FRANCZYZA else v}”")
        out.append({"sezon": sezon, "data": data.isoformat(), "start": _start(data, _komorka(w, "game_start_time")),
                    "dom": FRANCZYZA[h], "gosc": FRANCZYZA[v], "dom_pkt": _komorka(w, "home_pts"),
                    "gosc_pkt": _komorka(w, "visitor_pts"), "koniec": "OT" if _komorka(w, "overtimes") else ""})
        puchar.append("Tournament" in uwagi or "Cup" in uwagi)
    # finał NBA Cup (jedyny mecz dnia) nie liczy się do sezonu zasadniczego – pozostałe mecze pucharu tak
    dni = Counter(x["data"] for x in out)
    out = [x for x, p in zip(out, puchar) if not (p and dni[x["data"]] == 1)]
    return out, koniec


def _zakres(miesiac, sezon):
    nazwa, _, rok = miesiac.partition("-")
    nr = MIESIACE.index(nazwa) + 1
    rok = int(rok) if rok else (sezon if nr >= 8 else sezon + 1)
    return dt.date(rok, nr, 1), dt.date(rok, nr, calendar.monthrange(rok, nr)[1])


def sezon_biezacy(dzis):
    """Rok rozpoczęcia bieżącego sezonu NBA (od sierpnia – nadchodzący)."""
    return dzis.year if dzis.month >= 8 else dzis.year - 1


def wczytaj_sezon(folder, sezon, teraz, pobierz=_pobierz):
    """Mecze sezonu z Basketball-Reference z pamięcią w folder/nba/sezon_<rok>.json: zakończone miesiące (wszystkie
    wyniki) nie są pobierane ponownie, miesiące blisko dziś – najwyżej co KOSZ_ODSWIEZ_MIN min, przyszłe – raz na dobę."""
    plik = os.path.join(folder, "nba", f"sezon_{sezon}.json")
    stan = {"miesiace": [], "lista_czas": 0, "czas": {}, "wiersze": {}, "koniec": {}}
    if os.path.exists(plik):
        with open(plik, encoding="utf-8") as f:
            stan.update(json.load(f))
    ts, dzis = teraz.timestamp(), teraz.date()
    rok_konca = sezon + 1
    if not stan["miesiace"] or (sezon >= sezon_biezacy(dzis) and ts - stan["lista_czas"] > 86400):
        stan["miesiace"] = miesiace_sezonu(_br(C.KOSZ_BR_URL.format(rok=rok_konca, miesiac=""), pobierz), rok_konca)
        stan["lista_czas"] = ts
    wiersze = []
    for m in stan["miesiace"]:
        od, do = _zakres(m, sezon)
        w, wiek = stan["wiersze"].get(m), ts - stan["czas"].get(m, 0)
        po_miesiacu = do + dt.timedelta(days=3)
        po_koncu = stan["czas"].get(m, 0) > dt.datetime.combine(po_miesiacu, dt.time()).timestamp()
        # zakończony: miesiąc minął, a wyniki są (albo strona była pobrana już po nim – np. odwołane mecze bez wyniku)
        gotowy = w is not None and po_miesiacu < dzis and (po_koncu or all(x["dom_pkt"] for x in w))
        if w is None:
            trzeba = True
        elif gotowy:
            trzeba = False
        elif any(x["data"] < dzis.isoformat() and not x["dom_pkt"] for x in w):
            trzeba = wiek > C.KOSZ_ODSWIEZ_WYNIKI_MIN * 60  # rozegrane mecze bez wyniku – sprawdzamy częściej
        elif od <= dzis + dt.timedelta(days=7) and do >= dzis - dt.timedelta(days=3):
            trzeba = wiek > C.KOSZ_ODSWIEZ_MIN * 60
        else:
            trzeba = wiek > 86400
        if trzeba:
            nowe, koniec = parsuj_miesiac(_br(C.KOSZ_BR_URL.format(rok=rok_konca, miesiac=f"-{m}"), pobierz), sezon)
            stan["wiersze"][m], stan["koniec"][m], stan["czas"][m] = nowe, koniec, ts
            os.makedirs(os.path.dirname(plik), exist_ok=True)
            with open(plik + ".tmp", "w", encoding="utf-8") as f:
                json.dump(stan, f)
            os.replace(plik + ".tmp", plik)
        wiersze += stan["wiersze"][m]
        if stan["koniec"].get(m):
            break
    return wiersze


def wczytaj(folder, teraz, pobierz=_pobierz):
    out = wczytaj_archiwum(folder, pobierz)
    for sezon in range(C.KOSZ_BR_OD, sezon_biezacy(teraz.date()) + 1):
        out += wczytaj_sezon(folder, sezon, teraz, pobierz)
    return out


def mecze_z_wierszy(wiersze):
    out = []
    for x in wiersze:
        wynik = None
        if x["dom_pkt"] not in ("", None) and x["gosc_pkt"] not in ("", None):
            wynik = (int(x["dom_pkt"]), int(x["gosc_pkt"]), x["koniec"] or "REG")
        start = dt.datetime.fromisoformat(x["start"]) if x.get("start") else None
        out.append(Mecz(dt.date.fromisoformat(x["data"]), start, int(x["sezon"]), x["dom"], x["gosc"],
                        NAZWA.get(x["dom"], x["dom"]), NAZWA.get(x["gosc"], x["gosc"]), wynik))
    return sorted(out, key=lambda m: (m.data, m.start or dt.datetime.min))


# ---------- zasady serii ----------

def trafiony(typ, h, a, koniec=""):
    return {"1": h > a, "2": a > h}[typ]


def _tekst(z, uklad, n, druz_dom, h, v, od):
    kto, rywal = (h, v) if druz_dom else (v, h)
    if uklad == "h2h":
        return f"{kto} wygrał z {rywal} {n} razy z rzędu, u siebie i na wyjeździe (od {od.year} r.)"
    gdzie = f"u siebie z {v}" if druz_dom else f"u {h}"
    return f"{kto} wygrał {gdzie} {n} razy z rzędu (od {od.year} r.)"


SPORT = sporty.Sport(
    kod="kosz", ikona="🏀", nazwa="Koszykówka", liga="NBA",
    zdania_druzyny={"W": ("1", "2")}, zdania_meczu={},
    trafiony=trafiony, tekst=_tekst,
    opis_typu={"1": "wygra {h} (licząc dogrywkę)", "2": "wygra {v} (licząc dogrywkę)"},
    krotko={"1": "wygra gosp.", "2": "wygra gość"},
    min_seria=C.KOSZ_MIN_SERIA, min_rzadkosc=C.KOSZ_MIN_RZADKOSC, prog_dnia=C.KOSZ_PROG_DNIA,
    maks_faktow=C.KOSZ_MAKS_FAKTOW, skutecznosc_od=C.KOSZ_SKUTECZNOSC_OD,
    dogrywki={"OT": " d."},
    opoznienie="Basketball-Reference dopisuje wyniki kilka godzin po meczach, rano czasu amerykańskiego",
    uwaga="Tylko sezon zasadniczy (bez play-in i play-offów); wygrana liczy się z dogrywką.")

ZRODLO = ("archiwum FiveThirtyEight do 2014/15 (github.com/fivethirtyeight/data) i Basketball-Reference od 2015/16 "
          "(terminarz i wyniki); franczyzy po przeprowadzkach liczone razem, np. Seattle → Oklahoma City")


def policz(gry, od, do):
    w = sporty.policz(SPORT, gry, od, do)
    w.zrodlo = ZRODLO
    return w


def zbierz(folder, dzis, od, do, pobierz=_pobierz):
    """Dane NBA i smaczki dla dni od..do; przy błędzie – None (strona bez paska) i ostrzeżenie na stderr."""
    try:
        teraz = dt.datetime.combine(dzis, dt.datetime.now().time())
        gry = mecze_z_wierszy(wczytaj(folder, teraz, pobierz))
    except (OSError, ValueError, KeyError) as ex:
        print(f"OSTRZEŻENIE: koszykówka (NBA) – nie udało się pobrać danych ({ex}); strona bez paska NBA.",
              file=sys.stderr)
        return None
    return policz(gry, od, do)
