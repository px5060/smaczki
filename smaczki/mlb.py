"""Baseball (MLB): dane i zasady serii – pasek „⚾ Baseball · MLB” w każdym dniu strony (silnik i wygląd: sporty.py).

Dane z oficjalnego API MLB (statsapi.mlb.com): sezony zasadnicze od 1901, jedno zapytanie na sezon, pamięć w
dane/mlb/sezon_<rok>.json – zakończone sezony pobierane raz, bieżący najwyżej co MLB_ODSWIEZ_MIN min. Identyfikatory
drużyn w API są stałe dla franczyzy (Montreal Expos = Washington Nationals, St. Louis Browns = Baltimore Orioles), więc
serie po przeprowadzkach liczą się razem. Jedyna seria to wygrana – w baseballu nie ma remisów (dawne mecze
przerwane remisem przerywają serię obu drużyn).
"""
import datetime as dt
import json
import os
import sys
import urllib.parse
from zoneinfo import ZoneInfo

from . import config as C
from . import sporty
from .data_loader import _pobierz
from .sporty import Mecz

PL = ZoneInfo("Europe/Warsaw")
POLA = ("dates,date,games,gamePk,gameDate,officialDate,season,status,codedGameState,detailedState,teams,away,home,"
        "team,id,name,score")
ZAKONCZONE = {"F", "O"}  # Final / Completed Early, Game Over


def _url(rok):
    return C.MLB_API + "?" + urllib.parse.urlencode({"sportId": 1, "gameType": "R", "season": rok, "fields": POLA})


def mecze_sezonu(dane):
    """Mecze z odpowiedzi API: jeden wpis na mecz (przełożony mecz ma ten sam gamePk – zostaje rozegrany albo
    ostatni termin), bez odwołanych i walkowerów."""
    po_id = {}
    for d in dane.get("dates", []):
        for g in d.get("games", []):
            st = g.get("status", {}).get("codedGameState", "")
            if st in ("C", "R"):  # odwołany, walkower
                continue
            stary = po_id.get(g["gamePk"])
            if stary is None or st in ZAKONCZONE or (stary["status"]["codedGameState"] not in ZAKONCZONE
                                                     and g["gameDate"] >= stary["gameDate"]):
                po_id[g["gamePk"]] = g
    out = []
    for g in po_id.values():
        st = g["status"]["codedGameState"]
        if st == "D" and g.get("teams", {}).get("home", {}).get("score") is None:
            continue  # przełożony bez nowego terminu
        h, a = g["teams"]["home"], g["teams"]["away"]
        wynik = st in ZAKONCZONE and h.get("score") is not None and a.get("score") is not None
        out.append({"id": g["gamePk"], "sezon": int(g.get("season") or g["officialDate"][:4]),
                    "data": g["officialDate"], "start": g.get("gameDate", ""),
                    "dom_id": h["team"]["id"], "gosc_id": a["team"]["id"],
                    "dom": h["team"].get("name", ""), "gosc": a["team"].get("name", ""),
                    "dom_pkt": h.get("score") if wynik else None, "gosc_pkt": a.get("score") if wynik else None})
    return sorted(out, key=lambda x: (x["data"], x["start"], x["id"]))


def wczytaj_sezon(folder, rok, teraz, pobierz=_pobierz):
    """Mecze sezonu z pamięcią w folder/mlb/sezon_<rok>.json (zakończony sezon – raz, bieżący – co jakiś czas)."""
    plik = os.path.join(folder, "mlb", f"sezon_{rok}.json")
    stan = None
    if os.path.exists(plik):
        with open(plik, encoding="utf-8") as f:
            stan = json.load(f)
    ts, dzis = teraz.timestamp(), teraz.date()
    if stan is not None:
        wiek = ts - stan["czas"]
        po_sezonie = stan["czas"] > dt.datetime(rok, 11, 15).timestamp()
        blisko = any(dt.date.fromisoformat(x["data"]) >= dzis - dt.timedelta(days=3)
                     and dt.date.fromisoformat(x["data"]) <= dzis + dt.timedelta(days=8) for x in stan["mecze"])
        czeka = any(x["dom_pkt"] is None and x["data"] < dzis.isoformat() for x in stan["mecze"])
        if po_sezonie or (rok < dzis.year and not czeka):
            return stan["mecze"]
        if wiek < (C.MLB_ODSWIEZ_MIN * 60 if (blisko or czeka) else 86400):
            return stan["mecze"]
    mecze = mecze_sezonu(json.loads(pobierz(_url(rok), timeout=120)))
    os.makedirs(os.path.dirname(plik), exist_ok=True)
    with open(plik + ".tmp", "w", encoding="utf-8") as f:
        json.dump({"czas": ts, "mecze": mecze}, f)
    os.replace(plik + ".tmp", plik)
    return mecze


def wczytaj(folder, teraz, pobierz=_pobierz):
    out = []
    for rok in range(C.MLB_OD, teraz.year + 1):
        out += wczytaj_sezon(folder, rok, teraz, pobierz)
    return out


def mecze_z_wierszy(wiersze):
    nazwy = {}
    for x in sorted(wiersze, key=lambda x: x["data"]):  # aktualna nazwa franczyzy = ostatnia w danych
        nazwy[x["dom_id"]], nazwy[x["gosc_id"]] = x["dom"] or nazwy.get(x["dom_id"]), x["gosc"] or nazwy.get(x["gosc_id"])
    out = []
    for x in wiersze:
        start = None
        if x.get("start"):
            start = dt.datetime.fromisoformat(x["start"].replace("Z", "+00:00")).astimezone(PL).replace(tzinfo=None)
        wynik = (x["dom_pkt"], x["gosc_pkt"], "") if x["dom_pkt"] is not None else None
        out.append(Mecz(dt.date.fromisoformat(x["data"]), start, x["sezon"], x["dom_id"], x["gosc_id"],
                        nazwy[x["dom_id"]], nazwy[x["gosc_id"]], wynik, str(x["id"])))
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
    kod="mlb", ikona="⚾", nazwa="Baseball", liga="MLB",
    zdania_druzyny={"W": ("1", "2")}, zdania_meczu={},
    trafiony=trafiony, tekst=_tekst,
    opis_typu={"1": "wygra {h}", "2": "wygra {v}"},
    krotko={"1": "wygra gosp.", "2": "wygra gość"},
    min_seria=C.MLB_MIN_SERIA, min_rzadkosc=C.MLB_MIN_RZADKOSC, prog_dnia=C.MLB_PROG_DNIA,
    maks_faktow=C.MLB_MAKS_FAKTOW, skutecznosc_od=C.MLB_SKUTECZNOSC_OD,
    uwaga="Tylko sezon zasadniczy (bez play-offów); drużyny grają serie 2–4 meczów z rzędu z tym samym rywalem.",
    opoznienie="API MLB podaje wynik zaraz po meczu, strona dociąga go przy najbliższym odświeżeniu",
    sezon_w_roku=True, gole="Runy")

ZRODLO = ("oficjalne API MLB (statsapi.mlb.com; sezony zasadnicze od 1901, franczyzy po przeprowadzkach liczone razem, "
          "np. Montreal Expos → Washington Nationals)")


def policz(gry, od, do):
    w = sporty.policz(SPORT, gry, od, do)
    w.zrodlo = ZRODLO
    return w


def zbierz(folder, dzis, od, do, pobierz=_pobierz):
    """Dane MLB i smaczki dla dni od..do; przy błędzie – None (strona bez paska) i ostrzeżenie na stderr."""
    try:
        teraz = dt.datetime.combine(dzis, dt.datetime.now().time())
        gry = mecze_z_wierszy(wczytaj(folder, teraz, pobierz))
    except (OSError, ValueError, KeyError) as ex:
        print(f"OSTRZEŻENIE: baseball (MLB) – nie udało się pobrać danych ({ex}); strona bez paska MLB.",
              file=sys.stderr)
        return None
    return policz(gry, od, do)
