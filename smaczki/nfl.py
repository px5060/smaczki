"""Futbol amerykański (NFL): dane i zasady serii – pasek „🏈 Futbol amerykański · NFL” (silnik i wygląd: sporty.py).

Dane z GitHuba: do sezonu 1998 archiwum FiveThirtyEight (nfl-elo-game, od 1920, z AFL 1960–69; bez AAFC 1946–49),
od 1999 nflverse (nfldata/games.csv – terminarz, wyniki i kursy bukmacherów na zwycięzcę od ok. 2006).
Tylko sezon zasadniczy. Jedyna seria to wygrana (z dogrywką); remis przerywa serię obu drużyn.
"""
import csv
import datetime as dt
import io
import os
import sys
import time
from zoneinfo import ZoneInfo

from . import config as C
from . import sporty
from .data_loader import _pobierz
from .sporty import Mecz

PL, ET = ZoneInfo("Europe/Warsaw"), ZoneInfo("America/New_York")
NAZWA = {"ARI": "Arizona Cardinals", "ATL": "Atlanta Falcons", "BAL": "Baltimore Ravens", "BUF": "Buffalo Bills",
         "CAR": "Carolina Panthers", "CHI": "Chicago Bears", "CIN": "Cincinnati Bengals", "CLE": "Cleveland Browns",
         "DAL": "Dallas Cowboys", "DEN": "Denver Broncos", "DET": "Detroit Lions", "GB": "Green Bay Packers",
         "HOU": "Houston Texans", "IND": "Indianapolis Colts", "JAX": "Jacksonville Jaguars",
         "KC": "Kansas City Chiefs", "LA": "Los Angeles Rams", "LAC": "Los Angeles Chargers", "LV": "Las Vegas Raiders",
         "MIA": "Miami Dolphins", "MIN": "Minnesota Vikings", "NE": "New England Patriots", "NO": "New Orleans Saints",
         "NYG": "New York Giants", "NYJ": "New York Jets", "PHI": "Philadelphia Eagles", "PIT": "Pittsburgh Steelers",
         "SEA": "Seattle Seahawks", "SF": "San Francisco 49ers", "TB": "Tampa Bay Buccaneers",
         "TEN": "Tennessee Titans", "WAS": "Washington Commanders"}
# dawne skróty franczyz -> dzisiejsze (archiwum FiveThirtyEight i starsze sezony nflverse)
SKROT = {"LAR": "LA", "STL": "LA", "OAK": "LV", "SD": "LAC", "WSH": "WAS"}
AAFC = {"CLE", "SF"}  # w sezonach 1946–49 grały w AAFC (osobna liga) – te mecze pomijamy


def _druzyna(k):
    k = SKROT.get(k, k)
    return k if k in NAZWA else None


def _plik(folder, nazwa, url, maks_wiek, pobierz):
    """Plik z GitHuba w folder/nfl/ – pobierany ponownie, gdy starszy niż maks_wiek sekund (None – nigdy)."""
    plik = os.path.join(folder, "nfl", nazwa)
    if os.path.exists(plik) and (maks_wiek is None or time.time() - os.path.getmtime(plik) < maks_wiek):
        with open(plik, encoding="utf-8") as f:
            return f.read()
    tresc = pobierz(url, timeout=120).decode("utf-8")
    os.makedirs(os.path.dirname(plik), exist_ok=True)
    with open(plik + ".tmp", "w", encoding="utf-8") as f:
        f.write(tresc)
    os.replace(plik + ".tmp", plik)
    return tresc


def archiwum(tekst):
    """Mecze sezonu zasadniczego sprzed NFL_NFLVERSE_OD z archiwum FiveThirtyEight (drużyny istniejące dziś)."""
    out = []
    for x in csv.DictReader(io.StringIO(tekst)):
        sezon = int(x["season"])
        if x["playoff"] != "0" or sezon >= C.NFL_NFLVERSE_OD:
            continue
        d, g = _druzyna(x["team1"]), _druzyna(x["team2"])
        if d is None or g is None or (sezon < 1950 and ({x["team1"], x["team2"]} & AAFC)):
            continue
        out.append({"id": "", "sezon": sezon, "data": x["date"], "start": "", "dom": d, "gosc": g,
                    "dom_pkt": x["score1"], "gosc_pkt": x["score2"], "koniec": "", "k1": "", "k2": ""})
    return out


def _start(data, godz):
    """Godzina z nflverse (czas wschodni USA, „13:00”) -> czas polski (ISO) albo ""."""
    try:
        h, m = map(int, godz.split(":"))
    except ValueError:
        return ""
    t = dt.datetime.fromisoformat(data).replace(hour=h, minute=m, tzinfo=ET).astimezone(PL)
    return t.replace(tzinfo=None).isoformat(timespec="minutes")


def kurs(moneyline):
    """Kurs amerykański (moneyline, np. -150 / +130) -> dziesiętny (1.67 / 2.30); brak – ""."""
    try:
        ml = float(moneyline)
    except (TypeError, ValueError):
        return ""
    if ml == 0:
        return ""
    return round(1 + (ml / 100 if ml > 0 else 100 / -ml), 3)


def nflverse(tekst):
    """Mecze sezonu zasadniczego od NFL_NFLVERSE_OD z nflverse: terminarz, wyniki i kursy na zwycięzcę."""
    out = []
    for x in csv.DictReader(io.StringIO(tekst)):
        if x["game_type"] != "REG" or int(x["season"]) < C.NFL_NFLVERSE_OD:
            continue
        d, g = _druzyna(x["home_team"]), _druzyna(x["away_team"])
        if d is None or g is None:
            continue
        out.append({"id": x["game_id"], "sezon": int(x["season"]), "data": x["gameday"],
                    "start": _start(x["gameday"], x["gametime"]), "dom": d, "gosc": g,
                    "dom_pkt": x["home_score"], "gosc_pkt": x["away_score"],
                    "koniec": "OT" if x["overtime"] == "1" else "",
                    "k1": kurs(x["home_moneyline"]), "k2": kurs(x["away_moneyline"])})
    return out


def wczytaj(folder, teraz, pobierz=_pobierz):
    stary = _plik(folder, "nfl_games_538.csv", C.NFL_ARCHIWUM_URL, None, pobierz)
    w_sezonie = teraz.month >= 9 or teraz.month <= 2
    nowy = _plik(folder, "games.csv", C.NFL_MECZE_URL, C.NFL_ODSWIEZ_MIN * 60 if w_sezonie else 86400, pobierz)
    return archiwum(stary) + nflverse(nowy)


def mecze_z_wierszy(wiersze):
    out = []
    for x in wiersze:
        wynik = None
        if x["dom_pkt"] not in ("", None) and x["gosc_pkt"] not in ("", None):
            wynik = (int(float(x["dom_pkt"])), int(float(x["gosc_pkt"])), x["koniec"] or "REG")
        kursy = {k: v for k, v in (("1", x["k1"]), ("2", x["k2"])) if v}
        out.append(Mecz(dt.date.fromisoformat(x["data"]), dt.datetime.fromisoformat(x["start"]) if x["start"] else None,
                        x["sezon"], x["dom"], x["gosc"], NAZWA[x["dom"]], NAZWA[x["gosc"]], wynik, x["id"],
                        kursy or None))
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
    kod="nfl", ikona="🏈", nazwa="Futbol amerykański", liga="NFL",
    zdania_druzyny={"W": ("1", "2")}, zdania_meczu={},
    trafiony=trafiony, tekst=_tekst,
    opis_typu={"1": "wygra {h} (licząc dogrywkę)", "2": "wygra {v} (licząc dogrywkę)"},
    krotko={"1": "wygra gosp.", "2": "wygra gość"},
    min_seria=C.NFL_MIN_SERIA, min_rzadkosc=C.NFL_MIN_RZADKOSC, prog_dnia=C.NFL_PROG_DNIA,
    maks_faktow=C.NFL_MAKS_FAKTOW, skutecznosc_od=C.NFL_SKUTECZNOSC_OD,
    dogrywki={"OT": " d."},
    uwaga="Tylko sezon zasadniczy, bez meczów przedsezonowych (bukmacherzy wliczają je do historii pary, "
          "stąd mogą pokazywać inne wyniki) i bez play-offów; drużyny z jednej dywizji grają ze sobą dwa razy "
          "w sezonie, inne – rzadko. "
          "Kurs – bukmacherski na zwycięzcę (nflverse).",
    zakres="Tylko sezon zasadniczy, bez meczów przedsezonowych.",
    opoznienie="nflverse dopisuje wyniki zwykle w ciągu kilku godzin po meczu")

ZRODLO = ("archiwum FiveThirtyEight do 1998 (github.com/fivethirtyeight/nfl-elo-game; od 1920, z AFL) i nflverse od 1999 "
          "(github.com/nflverse/nfldata – terminarz, wyniki, kursy bukmacherów); franczyzy po przeprowadzkach liczone "
          "razem, np. Oakland → Las Vegas Raiders")


def policz(gry, od, do):
    w = sporty.policz(SPORT, gry, od, do)
    w.zrodlo = ZRODLO
    return w


def zbierz(folder, dzis, od, do, pobierz=_pobierz):
    """Dane NFL i smaczki dla dni od..do; przy błędzie – None (strona bez paska) i ostrzeżenie na stderr."""
    try:
        teraz = dt.datetime.combine(dzis, dt.datetime.now().time())
        gry = mecze_z_wierszy(wczytaj(folder, teraz, pobierz))
    except (OSError, ValueError, KeyError) as ex:
        print(f"OSTRZEŻENIE: futbol amerykański (NFL) – nie udało się pobrać danych ({ex}); strona bez paska NFL.",
              file=sys.stderr)
        return None
    return policz(gry, od, do)
